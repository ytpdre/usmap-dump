"""Validate GLB structure: chunks, images/textures/materials, accessor bounds."""
import sys, json, struct

def check(path):
    data = open(path, 'rb').read()
    magic, ver, total = struct.unpack_from('<III', data, 0)
    errs = []
    if magic != 0x46546C67:
        errs.append('bad magic')
    if ver != 2:
        errs.append('bad version %s' % ver)
    if total != len(data):
        errs.append('declared total %d != actual %d' % (total, len(data)))
    off, js, bin_ = 12, None, b''
    while off < total:
        clen, ctype = struct.unpack_from('<II', data, off)
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode('utf-8'))
        elif ctype == 0x004E4942:
            bin_ = chunk
        off += 8 + clen
    g = js
    ntri = 0
    for bv in g['bufferViews']:
        if bv.get('byteOffset', 0) + bv['byteLength'] > len(bin_):
            errs.append('bufferView out of range')
    for a in g['accessors']:
        if a['bufferView'] >= len(g['bufferViews']):
            errs.append('accessor bufferView oob')
    for mi, m in enumerate(g['meshes']):
        for p in m['primitives']:
            if p.get('material', 0) >= len(g.get('materials') or []):
                errs.append('mesh %d primitive material oob' % mi)
            cnt = g['accessors'][p['indices']]['count']
            ntri += cnt // 3
            if 'TEXCOORD_0' not in p['attributes']:
                errs.append('mesh %d primitive lacks UV' % mi)
    imgs = g.get('images') or []
    texs = g.get('textures') or []
    for t in texs:
        if t['source'] >= len(imgs):
            errs.append('texture source oob')
    for im in imgs:
        bv = g['bufferViews'][im['bufferView']]
        raw = bin_[bv.get('byteOffset', 0): bv.get('byteOffset', 0) + bv['byteLength']]
        if not raw.startswith(b'\x89PNG'):
            errs.append('image not png')
    textured = sum(1 for m in g.get('materials') or []
                   if m.get('pbrMetallicRoughness', {}).get('baseColorTexture'))
    print('%-28s size=%8.2f MB  meshes=%d prims=%d tris=%d mats=%d textured=%d images=%d  %s'
          % (path.split('/')[-1], len(data) / 1048576.0, len(g['meshes']),
             sum(len(m['primitives']) for m in g['meshes']), ntri,
             len(g.get('materials') or []), textured, len(imgs),
             'OK' if not errs else 'ERRORS: ' + '; '.join(sorted(set(errs)))))


if __name__ == '__main__':
    for p in sys.argv[1:]:
        check(p)
