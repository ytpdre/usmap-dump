#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""UE5EA GLB 贴图绑定客观审计（CI 内运行）。

对每个模型输出：
  texture-audit.csv        材质级：贴图索引/字节/复用组/UV bbox/UV 越界率/贴图采样色统计
  tex-audit-summary.md     汇总：复用组、UV 越界、低信息量贴图、疑似语义不符
  matiso/<MODEL>.png       材质隔离伪彩图（人眼确认几何分区）
用法：python tex_audit.py --src <glb目录> --out <输出目录>
"""
import os, sys, csv, json, math, colorsys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meshops as M
from PIL import Image, ImageDraw

W = 420
H = 620
SAMPLE_MAX = 2500


def load_tex(j, bin_):
    texs = []
    for im in j.get('images', []):
        try:
            bv = j['bufferViews'][im['bufferView']]
            off = bv.get('byteOffset', 0)
            data = bytes(bin_[off:off + bv['byteLength']])
            texs.append(Image.open(__import__('io').BytesIO(data)).convert('RGBA'))
        except Exception:
            texs.append(None)
    return texs


def uv_of(px, py, w, h):
    # glTF UV 原点左下，PIL 原点左上
    x = int(px % 1.0 * (w - 1))
    y = int((1.0 - (py % 1.0)) * (h - 1))
    return max(0, min(w - 1, x)), max(0, min(h - 1, y))


def stat_colors(cols):
    n = len(cols)
    if n == 0:
        return None
    r = sum(c[0] for c in cols) / n
    g = sum(c[1] for c in cols) / n
    b = sum(c[2] for c in cols) / n
    var = sum((c[0] - r) ** 2 + (c[1] - g) ** 2 + (c[2] - b) ** 2 for c in cols) / n
    hh, ll, ss = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    return dict(r=r, g=g, b=b, std=math.sqrt(var), hue=hh * 360.0, lit=ll, sat=ss)


def audit_one(path, outdir):
    name = os.path.splitext(os.path.basename(path))[0]
    j, bin_ = M.load(path)
    texs = load_tex(j, bin_)
    bvs = j.get('bufferViews', [])
    isz = [bvs[im['bufferView']]['byteLength'] if 'bufferView' in im else 0 for im in j.get('images', [])]
    rows = []
    uvacc = {}       # material -> list of (uvx,uvy)
    uvoob = {}       # material -> [n_tri, n_oob]
    tris = {}        # material -> triangle list for matiso
    matnames = [m.get('name', 'Slot%02d' % i) for i, m in enumerate(j.get('materials', []))]

    for mesh in j.get('meshes', []):
        for pr in mesh.get('primitives', []):
            mi = pr.get('material', 0)
            at = pr.get('attributes', {})
            if 'POSITION' not in at:
                continue
            pos = M.acc_read(j, bin_, at['POSITION'])
            uvs = M.acc_read(j, bin_, at['TEXCOORD_0']) if 'TEXCOORD_0' in at else None
            idx = [v[0] for v in M.acc_read(j, bin_, pr['indices'])] if 'indices' in pr else list(range(len(pos)))
            lst = tris.setdefault(mi, [])
            uvl = uvacc.setdefault(mi, [])
            oob = uvoob.setdefault(mi, [0, 0])
            step = max(1, len(idx) // 3 // 4000)
            for k in range(0, len(idx) - 2, 3):
                a, b, c = idx[k], idx[k + 1], idx[k + 2]
                pa, pb, pc = pos[a], pos[b], pos[c]
                lst.append((pa, pb, pc))
                if uvs is None:
                    continue
                ua, ub, uc = uvs[a], uvs[b], uvs[c]
                ux = (ua[0] + ub[0] + uc[0]) / 3.0
                uy = (ua[1] + ub[1] + uc[1]) / 3.0
                if (k // 3) % step == 0 and len(uvl) < SAMPLE_MAX:
                    uvl.append((ux, uy))
                oob[0] += 1
                if not (-0.001 <= ux <= 1.001 and -0.001 <= uy <= 1.001):
                    oob[1] += 1

    groups = {}
    for mi, nm in enumerate(matnames):
        pbr = j['materials'][mi].get('pbrMetallicRoughness', {})
        tint = pbr.get('baseColorTexture', {}).get('index')
        src = j['textures'][tint].get('source') if tint is not None and tint < len(j.get('textures', [])) else None
        bcf = pbr.get('baseColorFactor', [1, 1, 1, 1])
        alpha = j['materials'][mi].get('alphaMode', 'OPAQUE')
        samples = uvacc.get(mi, [])
        cols = []
        st = None
        if src is not None and src < len(texs) and texs[src] is not None and samples:
            img = texs[src]
            for ux, uy in samples:
                x, y = uv_of(ux, uy, img.size[0], img.size[1])
                p = img.getpixel((x, y))
                cols.append(p[:3])
            st = stat_colors(cols)
        if src is not None:
            groups.setdefault(src, []).append(nm)
        n_oob, n_oob_hit = uvoob.get(mi, [0, 0])
        rows.append(dict(
            model=name, mat_index=mi, material=nm,
            tex=tint if tint is not None else '',
            img=src if src is not None else '',
            img_bytes=isz[src] if src is not None and src < len(isz) else '',
            flat_rgb='%.3f,%.3f,%.3f' % (bcf[0], bcf[1], bcf[2]) if tint is None else '',
            alpha_mode=alpha,
            tris=len(tris.get(mi, [])),
            uv_samples=len(samples),
            uv_oob_ratio='%.4f' % (n_oob_hit / n_oob if n_oob else 0),
            sample_rgb=('%.0f,%.0f,%.0f' % (st['r'], st['g'], st['b'])) if st else '',
            sample_std='%.1f' % st['std'] if st else '',
            sample_hue='%.0f' % st['hue'] if st else '',
            sample_lit='%.2f' % st['lit'] if st else '',
        ))

    # 材质隔离伪彩图
    allt = []
    for mi, lst in tris.items():
        allt.extend([(t, mi) for t in lst])
    if allt:
        xs = [v[0] for t, _ in allt for v in t]
        ys = [v[1] for t, _ in allt for v in t]
        zs = [v[2] for t, _ in allt for v in t]
        bbox = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
        img = Image.new('RGB', (W, H), (28, 30, 36))
        dr = ImageDraw.Draw(img)
        cx = (bbox[0] + bbox[3]) / 2.0
        cz = (bbox[2] + bbox[5]) / 2.0
        hgt = max(1e-6, bbox[4] - bbox[1])
        sc = (H * 0.92) / hgt
        pal = [(230, 90, 90), (90, 200, 120), (100, 150, 240), (240, 200, 90), (200, 110, 230),
               (90, 220, 220), (235, 150, 90), (170, 170, 170), (120, 240, 160), (250, 120, 200),
               (150, 120, 90), (90, 120, 160), (210, 210, 120), (140, 90, 200), (110, 200, 250),
               (200, 160, 130), (250, 250, 250), (120, 60, 60), (60, 120, 60), (60, 60, 120),
               (240, 160, 160), (160, 240, 160), (160, 160, 240), (220, 180, 100), (100, 220, 180),
               (180, 100, 220), (220, 220, 220), (80, 80, 80), (200, 60, 60), (60, 200, 60),
               (60, 60, 200), (240, 130, 60), (130, 60, 240), (60, 240, 130), (240, 60, 130),
               (128, 200, 200), (200, 128, 200), (200, 200, 128), (128, 128, 200), (200, 128, 128)]
        for t, mi in allt:
            pts = [((v[0] - cx) * sc + W / 2.0, H - (v[1] - bbox[1]) * sc - H * 0.04) for v in t]
            dr.polygon(pts, fill=pal[mi % len(pal)])
        os.makedirs(os.path.join(outdir, 'matiso'), exist_ok=True)
        img.save(os.path.join(outdir, 'matiso', '%s.png' % name))

    return rows, groups


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    allrows = []
    summary = []
    for f in sorted(os.listdir(a.src)):
        if not f.lower().endswith('.glb'):
            continue
        rows, groups = audit_one(os.path.join(a.src, f), a.out)
        allrows.extend(rows)
        name = os.path.splitext(f)[0]
        summary.append('### %s' % name)
        reuse = {k: v for k, v in groups.items() if len(v) > 1}
        for src, lst in sorted(reuse.items(), key=lambda x: -len(x[1])):
            summary.append('- 贴图 img#%d 被 %d 个材质共用：%s' % (src, len(lst), ', '.join(lst)))
        flat = [r['material'] for r in rows if r['tex'] == '']
        summary.append('- 纯色材质 %d 个：%s' % (len(flat), ', '.join(flat) if flat else '无'))
        oob = [r for r in rows if float(r['uv_oob_ratio']) > 0.02]
        if oob:
            summary.append('- UV 越界材质：%s' % ', '.join('%s(%.1f%%)' % (r['material'], float(r['uv_oob_ratio']) * 100) for r in oob))
        low = [r for r in rows if r['sample_std'] and float(r['sample_std']) < 8.0 and r['tex'] != '']
        if low:
            summary.append('- 贴图区域近乎单色（std<8）：%s' % ', '.join('%s(std=%s)' % (r['material'], r['sample_std']) for r in low))
        summary.append('')

    with open(os.path.join(a.out, 'texture-audit.csv'), 'w', newline='', encoding='utf-8') as fh:
        wr = csv.DictWriter(fh, fieldnames=list(allrows[0].keys()))
        wr.writeheader()
        for r in allrows:
            wr.writerow(r)
    with open(os.path.join(a.out, 'tex-audit-summary.md'), 'w', encoding='utf-8') as fh:
        fh.write('# 贴图绑定审计\n\n')
        fh.write('\n'.join(summary))
    print('[audit] models=%d rows=%d' % (len(set(r['model'] for r in allrows)), len(allrows)))


if __name__ == '__main__':
    main()
