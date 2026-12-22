"""PNG -> WebP 批量转换 + 索引生成。"""
import argparse, glob, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor, as_completed
from PIL import Image

Image.MAX_IMAGE_PIXELS = None


def conv(args):
    src, outdir, base, q, maxsize = args
    t0 = time.time()
    try:
        r = os.path.relpath(src, base)
        dst = os.path.join(outdir, os.path.splitext(r)[0] + '.webp')
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        im = Image.open(src)
        if maxsize and max(im.size) > maxsize:
            im.thumbnail((maxsize, maxsize), Image.LANCZOS)
        if im.mode not in ('RGB', 'RGBA'):
            im = im.convert('RGBA')
        im.save(dst, 'WEBP', quality=q, method=4)
        return dict(ok=True, src=r, out=os.path.relpath(dst, os.path.dirname(outdir)),
                    src_bytes=os.path.getsize(src), bytes=os.path.getsize(dst),
                    w=im.size[0], h=im.size[1], sec=round(time.time()-t0, 2))
    except Exception as e:
        return dict(ok=False, src=src, error='%s: %s' % (type(e).__name__, e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='ext')
    ap.add_argument('--out', default='outwebp')
    ap.add_argument('--quality', type=int, default=85)
    ap.add_argument('--max-size', type=int, default=0)
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    files = sorted(glob.glob(os.path.join(a.src, '**', '*.png'), recursive=True))
    print('png files:', len(files), flush=True)
    jobs = [(f, a.out, a.src, a.quality, a.max_size) for f in files]
    res = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(conv, j) for j in jobs]
        for i, f in enumerate(as_completed(futs), 1):
            r = f.result()
            res.append(r)
            if i % 200 == 0 or not r['ok']:
                print('[%d/%d] %s %s' % (i, len(files), 'OK' if r['ok'] else 'FAIL', r.get('src')), flush=True)
    ok = [r for r in res if r['ok']]
    bad = [r for r in res if not r['ok']]
    idx = dict(generated=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
               quality=a.quality, max_size=a.max_size,
               count=len(ok), fails=len(bad),
               src_bytes=sum(r['src_bytes'] for r in ok),
               out_bytes=sum(r['bytes'] for r in ok),
               files=[dict(p=r['out'], w=r['w'], h=r['h'], b=r['bytes'], ob=r['src_bytes']) for r in ok],
               errors=[dict(src=r['src'], error=r['error']) for r in bad[:50]])
    with open(os.path.join(a.out, 'textures.json'), 'w') as fh:
        json.dump(idx, fh, ensure_ascii=False)
    print('done count=%d fails=%d  src=%.1fMB out=%.1fMB  ratio=%.1f%%' % (
        len(ok), len(bad), idx['src_bytes']/1e6, idx['out_bytes']/1e6,
        100.0*idx['out_bytes']/max(idx['src_bytes'], 1)))


if __name__ == '__main__':
    main()
