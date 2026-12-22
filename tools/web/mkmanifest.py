"""把 tools/gltf/convert.py 产出的 manifest.json 裁剪为网页端索引（按骨骼签名分组）。

用法:
  python3 mkmanifest.py --manifest out/gltf/manifest.json --out site/manifest.json
"""
import argparse, json, os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--prefix-glb', default='glb')
    a = ap.parse_args()

    mf = json.load(open(a.manifest, encoding='utf-8'))
    meshes = [m for m in mf.get('meshes', []) if m.get('ok', True)]
    anims = [a_ for a_ in mf.get('anims', []) if a_.get('ok', True)]

    def out_of(d):
        return ((d.get('glb') or d.get('out') or '')).replace('\\', '/').lstrip('/')

    def stem(p):
        return os.path.splitext(os.path.basename(p))[0]

    groups = {}
    for m in meshes:
        sig = m.get('bone_sig') or 'unknown'
        g = groups.setdefault(sig, dict(sig=sig, bones=m.get('bones') or 0, meshes=[], anims=[]))
        g['bones'] = max(g['bones'], m.get('bones') or 0)
        g['meshes'].append(out_of(m))

    # 动画按骨骼子集关系挂到组上
    anim_title = {}
    for an in anims:
        anim_title[an.get('name')] = out_of(an)
    for g in groups.values():
        for m in meshes:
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
        counts=dict(meshes=len(meshes), anims=len(anims),
                    fails=len([f for f in (mf.get('fails') or []) if f]),
                    groups=len(groups)),
        meshes=[dict(out=out_of(m), title=stem(out_of(m)), bytes=m.get('bytes'),
                     verts=m.get('verts'), tris=m.get('tris'), bones=m.get('bones'),
                     bone_sig=m.get('bone_sig'), mats=m.get('mats', 0),
                     tex_mats=m.get('tex_mats', 0), imgs=m.get('imgs', 0),
                     mat_bind=m.get('mat_bind') or [],
                     anims=[stem(anim_title[n]) for n in (m.get('compatible_anims') or [])
                            if n in anim_title])
                for m in meshes],
        anims=[dict(out=out_of(an), title=stem(out_of(an)), name=an.get('name'),
                    frames=an.get('frames'), rate=an.get('rate'), dur=an.get('dur'),
                    bones=an.get('bones'), bytes=an.get('bytes')) for an in anims],
        groups=sorted(groups.values(), key=lambda g: (-len(g['meshes']), g['sig'])),
        fails=[f for f in (mf.get('fails') or []) if f],
    )
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(site, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    paired = sum(1 for m in site['meshes'] if m['anims'])
    print('site manifest: meshes=%d anims=%d groups=%d paired=%d/%d textured=%d'
          % (len(site['meshes']), len(site['anims']), len(site['groups']),
             paired, len(site['meshes']), sum(1 for m in site['meshes'] if m['imgs'])))
    for g in site['groups'][:10]:
        print('  group %s bones=%d meshes=%d anims=%d'
              % (g['sig'], g['bones'], len(g['meshes']), len(g['anims'])))


if __name__ == '__main__':
    main()
