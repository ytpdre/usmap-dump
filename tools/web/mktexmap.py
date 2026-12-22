"""材质槽 -> 贴图(webp) 启发式映射，输出 texmap.json 供网页端预选。

用法:
  python3 mktexmap.py --manifest outgltf/manifest.json --tex-dir outwebp --out site/texmap.json
"""
import argparse, json, os, re, glob

STOP = {'tex', 'texture', 'mat', 'material', 'm', 't', 'png', 'webp', 'd', 'diffuse',
        'basecolor', 'bc', 'albedo', 'color', 'col', 's', 'n'}


def norm(s):
    return re.sub(r'[^a-z0-9]+', '', (s or '').lower())


def toks(s):
    out = []
    for t in re.split(r'[^A-Za-z0-9]+', (s or '')):
        t = t.lower()
        if len(t) >= 2 and t not in STOP:
            out.append(t)
    return out


def char_overlap(a, b):
    if not a or not b:
        return 0.0
    common = sum(min(a.count(c), b.count(c)) for c in set(a))
    return common / float(max(len(a), len(b)))


def score(mat, tex_stub):
    mn, tn = norm(mat), norm(tex_stub)
    if not mn or not tn:
        return 0.0
    sc = 0.0
    if mn == tn:
        sc += 200
    if mn in tn:
        sc += 90 + 40.0 * len(mn) / max(len(tn), 1)
    elif tn in mn:
        sc += 70 + 30.0 * len(tn) / max(len(mn), 1)
    else:
        sc += 60.0 * char_overlap(mn, tn)
    mt, tt = set(toks(mat)), set(toks(tex_stub))
    sc += 15.0 * len(mt & tt)
    if mt and tt and toks(mat)[0] == toks(tex_stub)[0]:
        sc += 20
    return round(sc, 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--tex-dir', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--topn', type=int, default=8)
    a = ap.parse_args()

    mf = json.load(open(a.manifest, encoding='utf-8'))
    mats = []
    seen = set()
    for m in mf.get('meshes', []):
        for nm in m.get('materials') or []:
            if nm and nm not in seen:
                seen.add(nm)
                mats.append(nm)

    texs = sorted(os.path.relpath(p, a.tex_dir).replace('\\', '/')
                  for p in glob.glob(os.path.join(a.tex_dir, '**', '*.webp'), recursive=True))
    stubs = [(t, os.path.splitext(os.path.basename(t))[0]) for t in texs]

    mapping = {}
    low_hit = 0
    for mat in mats:
        ranked = sorted(((score(mat, s), t) for t, s in stubs), key=lambda x: (-x[0], x[1]))
        top = [dict(tex=t, score=s) for s, t in ranked[:a.topn] if s > 0]
        if not top or top[0]['score'] < 60:
            low_hit += 1
        mapping[mat] = top

    out = dict(textures=texs, material_count=len(mats), texture_count=len(texs),
               low_confidence=low_hit, map=mapping)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(out, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False)
    print('materials=%d textures=%d low_confidence=%d -> %s'
          % (len(mats), len(texs), low_hit, a.out))


if __name__ == '__main__':
    main()
