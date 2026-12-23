"""批处理：PSK/PSKX -> GLB（含贴图内嵌），PSA -> 动画 GLB，生成 manifest + viewer.html。

用法:
  python3 convert.py --psk-dir out/sk_psk3 --psa-dir out/anim_psa --out out/gltf \
      [--tex-dir out/webp] [--limit N] [--workers 4]
"""
import argparse
import glob
import hashlib
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matmap
import psklib
import psk2gltf
import psa2gltf

_TEX = {}       # basename(lower) -> path
_CACHE = {}     # path -> (bytes, mime)


def rel(p, base):
    return os.path.relpath(p, base).replace('\\', '/')


def build_tex_index(tex_dir):
    """索引贴图目录，返回 {basename小写: 路径}。同名优先 png/webp 中先出现的。"""
    idx = {}
    if not tex_dir or not os.path.isdir(tex_dir):
        return idx
    exts = ('.webp', '.png', '.jpg')
    for root, _dirs, files in os.walk(tex_dir):
        for f in files:
            stem, ext = os.path.splitext(f)
            if ext.lower() not in exts:
                continue
            idx.setdefault(stem.lower(), os.path.join(root, f))
    return idx


def ensure_tex(tex_dir):
    """worker 内按需构建贴图索引（兼容 spawn/fork 两种进程启动方式）。"""
    global _TEX
    if _TEX or not tex_dir:
        return
    _TEX = build_tex_index(tex_dir)
    print('[worker %d] tex index %d' % (os.getpid(), len(_TEX)), flush=True)


def make_resolver():
    """worker 内使用的材质解析器（依赖 fork 继承的 _TEX）。"""
    def resolver(material):
        spec = matmap.resolve(material)
        tex = spec.get('tex')
        if tex:
            p = _TEX.get(tex.lower())
            if p:
                hit = _CACHE.get(p)
                if hit is None:
                    mime = 'image/webp' if p.lower().endswith('.webp') else 'image/png'
                    with open(p, 'rb') as fh:
                        hit = (fh.read(), mime)
                    _CACHE[p] = hit
                spec['tex'] = hit
            else:
                spec['tex'] = None
                spec['how'] = 'color-nomatch'
        return spec
    return resolver


def do_psk(args):
    src, outdir, base, tex_dir = args
    t0 = time.time()
    try:
        ensure_tex(tex_dir)
        d = psklib.parse_psk(src)
        name = os.path.splitext(os.path.basename(src))[0]
        if not d.get('npoints') or not d.get('faces'):
            # 仅骨架/无几何的 pskx：不产出空 GLB，改存骨骼定义供动画绑定
            r0 = rel(src, base)
            dst0 = os.path.join(outdir, 'skeletons', os.path.splitext(r0)[0] + '.json')
            os.makedirs(os.path.dirname(dst0), exist_ok=True)
            b0 = sorted(b['name'] for b in d['bones'])
            sig0 = hashlib.sha1('\n'.join(b0).encode()).hexdigest()[:12]
            with open(dst0, 'w', encoding='utf-8') as fh:
                json.dump(dict(src=r0, bone_sig=sig0, bone_names=b0, bones=d['bones'],
                               chunks=[c0[0] for c0 in d.get('chunks', [])]), fh, ensure_ascii=False)
            return dict(ok=True, type='skeleton', src=r0, out=rel(dst0, outdir),
                        bytes=os.path.getsize(dst0), verts=0, tris=0, bones=len(b0),
                        bone_sig=sig0, bone_names=b0, sec=round(time.time() - t0, 2))
        resolver = make_resolver() if _TEX else None
        glb, st = psk2gltf.build_glb(d, resolver=resolver, name=name)
        r = rel(src, base)
        dst = os.path.join(outdir, os.path.splitext(r)[0] + '.glb')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as fh:
            fh.write(glb)
        bones = sorted(b['name'] for b in d['bones'])
        return dict(ok=True, type='mesh', src=r, out=rel(dst, outdir),
                    bytes=len(glb), verts=st['verts'], tris=st['tris'], bones=len(bones),
                    mats=st['mats'], tex_mats=st['tex_mats'], imgs=st['imgs'],
                    mat_bind=[b['name'] + ('*' if b['bind'] == 'tex' else '') for b in st['mat_bind']],
                    bone_sig=hashlib.sha1('\n'.join(bones).encode()).hexdigest()[:12],
                    bone_names=bones, materials=[m[0] for m in d['materials']],
                    sec=round(time.time() - t0, 2))
    except Exception as e:
        return dict(ok=False, type='mesh', src=src, error='%s: %s' % (type(e).__name__, e),
                    tb=traceback.format_exc()[-800:])


def do_psa(args):
    src, outdir, base, _tex_dir = args
    t0 = time.time()
    try:
        d = psa2gltf.parse_psa(src)
        name = os.path.splitext(os.path.basename(src))[0]
        glb, st = psa2gltf.build_anim_glb(d, name=name)
        r = rel(src, base)
        dst = os.path.join(outdir, os.path.splitext(r)[0] + '.glb')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, 'wb') as fh:
            fh.write(glb)
        bones = sorted(b['name'] for b in d['bones'])
        return dict(ok=True, type='anim', src=r, out=rel(dst, outdir),
                    bytes=len(glb), name=st.get('name') or name, frames=st.get('frames', 0),
                    rate=st.get('rate', 0), dur=st.get('dur', 0), bones=len(bones),
                    bone_sig=hashlib.sha1('\n'.join(bones).encode()).hexdigest()[:12],
                    bone_names=bones, sec=round(time.time() - t0, 2))
    except Exception as e:
        return dict(ok=False, type='anim', src=src, error='%s: %s' % (type(e).__name__, e),
                    tb=traceback.format_exc()[-800:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--psk-dir', default='out/sk_psk3')
    ap.add_argument('--psa-dir', default='out/anim_psa')
    ap.add_argument('--tex-dir', default='')
    ap.add_argument('--out', default='out/gltf')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--no-viewer', action='store_true')
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    global _TEX
    _TEX = build_tex_index(a.tex_dir)
    print('tex index: %d files from %s' % (len(_TEX), a.tex_dir or '(none)'), flush=True)

    psk_files = sorted(glob.glob(os.path.join(a.psk_dir, '**', '*.psk*'), recursive=True))
    psa_files = sorted(glob.glob(os.path.join(a.psa_dir, '**', '*.psa'), recursive=True))
    if a.limit:
        psk_files = psk_files[:a.limit]
        psa_files = psa_files[:a.limit]
    print('psk=%d psa=%d workers=%d' % (len(psk_files), len(psa_files), a.workers), flush=True)

    jobs = [(f, a.out, a.psk_dir, a.tex_dir) for f in psk_files] + [(f, a.out, a.psa_dir, a.tex_dir) for f in psa_files]
    fns = [do_psk] * len(psk_files) + [do_psa] * len(psa_files)

    results = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(fn, arg): arg[0] for arg, fn in zip(jobs, fns)}
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            results.append(r)
            if i % 10 == 0 or not r['ok']:
                print('[%d/%d] %s %s %s' % (i, len(jobs), 'OK ' if r['ok'] else 'FAIL',
                                            r.get('src'), r.get('error', '')), flush=True)

    meshes = [r for r in results if r['ok'] and r['type'] == 'mesh']
    anims = [r for r in results if r['ok'] and r['type'] == 'anim']
    skeletons = [r for r in results if r['ok'] and r['type'] == 'skeleton']
    fails = [r for r in results if not r['ok']]

    anim_names = [a_['name'] for a_ in anims]
    for m in meshes:
        ms = set(m['bone_names'])
        m['compatible_anims'] = sorted({a_['name'] for a_ in anims if set(a_['bone_names']) <= ms})
    for sk in skeletons:
        ss = set(sk['bone_names'])
        sk['compatible_anims'] = sorted({a_['name'] for a_ in anims if set(a_['bone_names']) <= ss})
        sk['compatible_meshes'] = [m['src'] for m in meshes if set(m['bone_names']) <= ss]
    for an in anims:
        an_s = set(an['bone_names'])
        an['compatible_meshes'] = [m['src'] for m in meshes if an_s <= set(m['bone_names'])]

    manifest = dict(
        title="Emilia's PLAYROOM",
        generated=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        counts=dict(meshes=len(meshes), anims=len(anims), skeletons=len(skeletons), fails=len(fails)),
        tex_index=len(_TEX),
        total_bytes=sum(r['bytes'] for r in results if r['ok']),
        texture_binding=matmap.table(),
        meshes=meshes, anims=anims, skeletons=skeletons,
        fails=[dict(src=f.get('src'), error=f.get('error')) for f in fails],
    )
    mp = os.path.join(a.out, 'manifest.json')
    with open(mp, 'w', encoding='utf-8') as fh:
        json.dump(manifest, fh, ensure_ascii=False)
    print('manifest ->', mp, flush=True)

    tex_bound = sum(m.get('tex_mats', 0) for m in meshes)
    tex_total = sum(m.get('mats', 0) for m in meshes)
    print('meshes=%d anims=%d skeletons=%d fails=%d bytes=%d' % (len(meshes), len(anims), len(skeletons), len(fails), manifest['total_bytes']))
    for f in fails[:40]:
        print('[fail] %s | %s' % (f.get('src'), f.get('error')), flush=True)
    for f in fails[:10]:
        if f.get('tb'):
            print('[fail-tb] %s\n%s' % (f.get('src'), f.get('tb')), flush=True)
    print('texture-bound materials: %d/%d (%.0f%%)' % (
        tex_bound, tex_total, 100.0 * tex_bound / max(1, tex_total)))
    print('meshes with compatible anims: %d/%d' % (
        sum(1 for m in meshes if m['compatible_anims']), len(meshes)))

    if not a.no_viewer:
        try:
            import mkviewer
            vp = os.path.join(a.out, 'viewer.html')
            n = mkviewer.build(mp, os.path.abspath(vp))
            print('viewer ->', os.path.abspath(vp), n, 'bytes', flush=True)
        except Exception as e:
            print('viewer failed:', e, flush=True)


if __name__ == '__main__':
    main()
