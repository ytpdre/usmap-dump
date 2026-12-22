"""把 tools/gltf/convert.py 产出的 manifest.json 裁剪为网页端索引（按骨骼签名分组）。

用法:
  python3 mkmanifest.py --manifest out/gltf/manifest.json --out site/manifest.json \
      [--fsroot site/glb]

--fsroot 给出站点上 GLB 的实际根目录：脚本会扫描其中真实的 .glb 文件，
把 manifest 里对不上实际文件（convert.py 按 PSK 目录拼路径，可能多一层同名目录）
的 out 字段纠正为真实相对路径，并统计纠正/未匹配数量，避免网页端 404。
"""
import argparse, json, os


def build_fs_index(fsroot):
    """basename -> [相对路径...]"""
    idx = {}
    for dirpath, _dirnames, files in os.walk(fsroot):
        for fn in files:
            if fn.lower().endswith('.glb'):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, fsroot).replace('\\', '/')
                idx.setdefault(fn.lower(), []).append(rel)
    return idx


def repair(out, fsroot, idx):
    """返回 (真实相对路径 或 None, 状态) 状态: ok / fixed / missing"""
    if not out:
        return None, 'missing'
    if fsroot:
        if os.path.isfile(os.path.join(fsroot, out)):
            return out, 'ok'
        cands = idx.get(os.path.basename(out).lower()) or []
        if len(cands) == 1:
            return cands[0], 'fixed'
        if len(cands) > 1:
            # 同名多份时按路径尾部重合度打分，取最优
            a = out.lower().split('/')
            best, score = None, -1
            for c in cands:
                b = c.lower().split('/')
                s = 0
                for x, y in zip(reversed(a), reversed(b)):
                    if x != y:
                        break
                    s += 1
                if s > score:
                    best, score = c, s
            return best, 'fixed'
        return None, 'missing'
    return out, 'ok'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--prefix-glb', default='glb')
    ap.add_argument('--fsroot', default='')
    a = ap.parse_args()

    mf = json.load(open(a.manifest, encoding='utf-8'))
    meshes = [m for m in mf.get('meshes', []) if m.get('ok', True)]
    anims = [a_ for a_ in mf.get('anims', []) if a_.get('ok', True)]

    idx = build_fs_index(a.fsroot) if a.fsroot else {}
    stat = dict(ok=0, fixed=0, missing=0)
    fixmap = {}

    def out_of(d):
        raw = ((d.get('glb') or d.get('out') or '')).replace('\\', '/').lstrip('/')
        p, st = repair(raw, a.fsroot, idx)
        stat[st] = stat.get(st, 0) + 1
        if st == 'fixed' and raw:
            fixmap[raw] = p
        return p

    def stem(p):
        return os.path.splitext(os.path.basename(p or ''))[0]

    groups = {}
    mesh_rows = []
    for m in meshes:
        p = out_of(m)
        sig = m.get('bone_sig') or 'unknown'
        g = groups.setdefault(sig, dict(sig=sig, bones=m.get('bones') or 0, meshes=[], anims=[]))
        g['bones'] = max(g['bones'], m.get('bones') or 0)
        if p:
            g['meshes'].append(p)
        mesh_rows.append((m, p))

    anim_title = {}
    anim_rows = []
    for an in anims:
        p = out_of(an)
        anim_title[an.get('name')] = p
        anim_rows.append((an, p))

    for g in groups.values():
        for m, _p in mesh_rows:
            if m.get('bone_sig') != g['sig']:
                continue
            for nm in (m.get('compatible_anims') or []):
                p = anim_title.get(nm)
                if p and p not in g['anims']:
                    g['anims'].append(p)
    for g in groups.values():
        g['anims'].sort()

    site = dict(
        title=mf.get('title') or "Emilia's PLAYROOM",
        generated=mf.get('generated'),
        glb_prefix=a.prefix_glb,
        tex_index=mf.get('tex_index', 0),
        counts=dict(meshes=len([1 for _m, p in mesh_rows if p]),
                    anims=len([1 for _a, p in anim_rows if p]),
                    fails=len([f for f in (mf.get('fails') or []) if f]),
                    groups=len(groups),
                    path_ok=stat.get('ok', 0), path_fixed=stat.get('fixed', 0),
                    path_missing=stat.get('missing', 0)),
        meshes=[dict(out=p, title=stem(p), bytes=m.get('bytes'),
                     verts=m.get('verts'), tris=m.get('tris'), bones=m.get('bones'),
                     bone_sig=m.get('bone_sig'), mats=m.get('mats', 0),
                     tex_mats=m.get('tex_mats', 0), imgs=m.get('imgs', 0),
                     mat_bind=m.get('mat_bind') or [],
                     anims=[stem(anim_title[n]) for n in (m.get('compatible_anims') or [])
                            if anim_title.get(n)])
                for m, p in mesh_rows if p],
        anims=[dict(out=p, title=stem(p), name=an.get('name'),
                    frames=an.get('frames'), rate=an.get('rate'), dur=an.get('dur'),
                    bones=an.get('bones'), bytes=an.get('bytes')) for an, p in anim_rows if p],
        groups=sorted(groups.values(), key=lambda g: (-len(g['meshes']), g['sig'])),
        fails=[f for f in (mf.get('fails') or []) if f],
        path_fix_sample=dict(list(fixmap.items())[:5]),
    )
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or '.', exist_ok=True)
    json.dump(site, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    paired = sum(1 for m in site['meshes'] if m['anims'])
    print('site manifest: meshes=%d anims=%d groups=%d paired=%d/%d textured=%d'
          % (len(site['meshes']), len(site['anims']), len(site['groups']),
             paired, len(site['meshes']), sum(1 for m in site['meshes'] if m['imgs'])))
    print('path check: ok=%d fixed=%d missing=%d (fsroot=%s)'
          % (stat.get('ok', 0), stat.get('fixed', 0), stat.get('missing', 0), a.fsroot or '-'))
    for raw, p in list(fixmap.items())[:3]:
        print('  fix %s -> %s' % (raw, p))
    for g in site['groups'][:10]:
        print('  group %s bones=%d meshes=%d anims=%d'
              % (g['sig'], g['bones'], len(g['meshes']), len(g['anims'])))


if __name__ == '__main__':
    main()
