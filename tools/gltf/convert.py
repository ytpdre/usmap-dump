"""批处理：PSK/PSKX -> GLB, PSA -> 动画 GLB, 生成 manifest（骨骼配对索引）。

用法:
  python3 convert.py --psk-dir out/sk_psk3 --psa-dir out/anim_psa --out out/gltf \
      [--limit N] [--workers 2]
"""
import argparse, glob, json, os, sys, hashlib, time, traceback
from concurrent.futures import ProcessPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import psklib
import psk2gltf
import psa2gltf


def rel(p, base):
    return os.path.relpath(p, base).replace('\\', '/')


def do_psk(args):
    src, outdir, base = args
    t0 = time.time()
    try:
        d = psklib.parse_psk(src)
        name = os.path.splitext(os.path.basename(src))[0]
        glb, st = psk2gltf.build_glb(d, name=name)
        r = rel(src, base)
        dst = os.path.join(outdir, os.path.splitext(r)[0] + '.glb')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, 'wb').write(glb)
        bones = sorted(b['name'] for b in d['bones'])
        return dict(ok=True, type='mesh', src=r, out=rel(dst, os.path.dirname(outdir)),
                    bytes=len(glb), verts=st['verts'], tris=st['tris'], bones=len(bones),
                    bone_sig=hashlib.sha1('\n'.join(bones).encode()).hexdigest()[:12],
                    bone_names=bones, materials=[m[0] for m in d['materials']],
                    sec=round(time.time()-t0, 2))
    except Exception as e:
        return dict(ok=False, type='mesh', src=src, error='%s: %s' % (type(e).__name__, e),
                    tb=traceback.format_exc()[-800:])


def do_psa(args):
    src, outdir, base = args
    t0 = time.time()
    try:
        d = psa2gltf.parse_psa(src)
        name = os.path.splitext(os.path.basename(src))[0]
        glb, st = psa2gltf.build_anim_glb(d, name=name)
        r = rel(src, base)
        dst = os.path.join(outdir, os.path.splitext(r)[0] + '.glb')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, 'wb').write(glb)
        bones = sorted(b['name'] for b in d['bones'])
        return dict(ok=True, type='anim', src=r, out=rel(dst, os.path.dirname(outdir)),
                    bytes=len(glb), name=st['name'], frames=st['frames'], rate=st['rate'],
                    bones=len(bones), bone_sig=hashlib.sha1('\n'.join(bones).encode()).hexdigest()[:12],
                    bone_names=bones, sec=round(time.time()-t0, 2))
    except Exception as e:
        return dict(ok=False, type='anim', src=src, error='%s: %s' % (type(e).__name__, e),
                    tb=traceback.format_exc()[-800:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--psk-dir', default='out/sk_psk3')
    ap.add_argument('--psa-dir', default='out/anim_psa')
    ap.add_argument('--out', default='out/gltf')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=2)
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    psk_files = sorted(glob.glob(os.path.join(a.psk_dir, '**', '*.psk*'), recursive=True))
    psa_files = sorted(glob.glob(os.path.join(a.psa_dir, '**', '*.psa'), recursive=True))
    if a.limit:
        psk_files = psk_files[:a.limit]
        psa_files = psa_files[:a.limit]
    print('psk=%d psa=%d' % (len(psk_files), len(psa_files)), flush=True)

    jobs = [(f, a.out, a.psk_dir) for f in psk_files] + [(f, a.out, a.psa_dir) for f in psa_files]
    fns = [do_psk]*len(psk_files) + [do_psa]*len(psa_files)

    results = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {}
        for (arg, fn) in zip(jobs, fns):
            futs[ex.submit(fn, arg)] = arg[0]
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            results.append(r)
            print('[%d/%d] %s %s %s' % (i, len(jobs), 'OK ' if r['ok'] else 'FAIL',
                                        r.get('src'), r.get('error', '')), flush=True)

    meshes = [r for r in results if r['ok'] and r['type'] == 'mesh']
    anims = [r for r in results if r['ok'] and r['type'] == 'anim']
    fails = [r for r in results if not r['ok']]

    # 骨骼配对：动画骨骼集合是否为模型骨骼集合的子集
    for m in meshes:
        ms = set(m['bone_names'])
        m['compatible_anims'] = [a_['name'] for a_ in anims if set(a_['bone_names']) <= ms]
    for an in anims:
        an_s = set(an['bone_names'])
        an['compatible_meshes'] = [m['src'] for m in meshes if an_s <= set(m['bone_names'])]

    manifest = dict(
        generated=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        counts=dict(meshes=len(meshes), anims=len(anims), fails=len(fails)),
        total_bytes=sum(r['bytes'] for r in results if r['ok']),
        meshes=meshes, anims=anims,
        fails=[dict(src=f.get('src'), error=f.get('error')) for f in fails],
    )
    mp = os.path.join(a.out, 'manifest.json')
    with open(mp, 'w') as fh:
        json.dump(manifest, fh, ensure_ascii=False)
    print('manifest ->', mp)
    print('meshes=%d anims=%d fails=%d bytes=%d' % (len(meshes), len(anims), len(fails), manifest['total_bytes']))
    paired = sum(1 for m in meshes if m['compatible_anims'])
    print('meshes with compatible anims: %d/%d' % (paired, len(meshes)))


if __name__ == '__main__':
    main()
