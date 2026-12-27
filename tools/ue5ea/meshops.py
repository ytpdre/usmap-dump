import json, struct, copy

FMT = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
CN = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}


def load(path):
    b = open(path, 'rb').read()
    assert b[:4] == b'glTF', path
    off = 12
    j = None
    bin_ = bytearray()
    while off < len(b):
        ln, ty = struct.unpack_from('<II', b, off)
        off += 8
        ch = b[off:off + ln]
        off += ln
        if ty == 0x4E4F534A:
            j = json.loads(ch)
        elif ty == 0x004E4942:
            bin_ = bytearray(ch)
    return j, bin_


def save(path, j, bin_):
    j['buffers'][0]['byteLength'] = len(bin_)
    js = json.dumps(j, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    js += b' ' * ((4 - len(js) % 4) % 4)
    bn = bytes(bin_) + b'\x00' * ((4 - len(bin_) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(bn)
    out = (struct.pack('<III', 0x46546C67, 2, total)
           + struct.pack('<II', len(js), 0x4E4F534A) + js
           + struct.pack('<II', len(bn), 0x004E4942) + bn)
    open(path, 'wb').write(out)


def acc_read(j, bin_, ai):
    a = j['accessors'][ai]
    bv = j['bufferViews'][a['bufferView']]
    fmt, sz = FMT[a['componentType']]
    n = CN[a['type']]
    start = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    stride = bv.get('byteStride') or sz * n
    out = []
    for i in range(a['count']):
        out.append(struct.unpack_from('<' + fmt * n, bin_, start + i * stride))
    return out


def acc_new(j, bin_, ctype, atype, values, target=None):
    fmt, sz = FMT[ctype]
    n = CN[atype]
    data = b''.join(struct.pack('<' + fmt * n, *v) for v in values)
    while len(bin_) % 4:
        bin_.append(0)
    off = len(bin_)
    bin_.extend(data)
    bv = {'buffer': 0, 'byteOffset': off, 'byteLength': len(data)}
    if target:
        bv['target'] = target
    j['bufferViews'].append(bv)
    acc = {'bufferView': len(j['bufferViews']) - 1, 'componentType': ctype,
           'count': len(values), 'type': atype}
    if atype == 'VEC3' and ctype == 5126:
        acc['min'] = [min(v[i] for v in values) for i in range(3)]
        acc['max'] = [max(v[i] for v in values) for i in range(3)]
    j['accessors'].append(acc)
    return len(j['accessors']) - 1


def add_material(j, name, rgb, roughness=0.7, metallic=0.0, alpha='OPAQUE'):
    m = {'name': name, 'alphaMode': alpha,
         'doubleSided': True,
         'pbrMetallicRoughness': {'baseColorFactor': [rgb[0], rgb[1], rgb[2], 1.0],
                                  'metallicFactor': metallic, 'roughnessFactor': roughness}}
    j['materials'].append(m)
    return len(j['materials']) - 1


def set_flat(j, mat_index, rgb, roughness=None, drop_tex=True):
    """把材质改成纯色（默认移除 baseColorTexture）"""
    m = j['materials'][mat_index]
    pbr = m.setdefault('pbrMetallicRoughness', {})
    pbr['baseColorFactor'] = [rgb[0], rgb[1], rgb[2], 1.0]
    if roughness is not None:
        pbr['roughnessFactor'] = roughness
    if drop_tex:
        pbr.pop('baseColorTexture', None)
    m.setdefault('alphaMode', 'OPAQUE')


def set_color_keep_tex(j, mat_index, rgb):
    m = j['materials'][mat_index]
    pbr = m.setdefault('pbrMetallicRoughness', {})
    pbr['baseColorFactor'] = [rgb[0], rgb[1], rgb[2], 1.0]


def split_primitive(j, bin_, mesh_i, prim_i, pred):
    """按三角形重心谓词把 primitive 拆成两个（pred 为 True 归 A，False 归 B）"""
    mesh = j['meshes'][mesh_i]
    pr = mesh['primitives'][prim_i]
    pos = acc_read(j, bin_, pr['attributes']['POSITION'])
    idx = [v[0] for v in acc_read(j, bin_, pr['indices'])] if 'indices' in pr else list(range(len(pos)))
    tris = [(idx[k], idx[k + 1], idx[k + 2]) for k in range(0, len(idx) - 2, 3)]

    def tri_key(t):
        cx = sum(pos[v][0] for v in t) / 3.0
        cy = sum(pos[v][1] for v in t) / 3.0
        cz = sum(pos[v][2] for v in t) / 3.0
        return (cx, cy, cz)

    A = [t for t in tris if pred(*tri_key(t))]
    B = [t for t in tris if not pred(*tri_key(t))]
    if not A or not B:
        return None

    def build(triset):
        remap = {}
        order = []
        for t in triset:
            for v in t:
                if v not in remap:
                    remap[v] = len(order)
                    order.append(v)
        attrs = {}
        for aname, ai in pr['attributes'].items():
            arr = acc_read(j, bin_, ai)
            ctype = j['accessors'][ai]['componentType']
            atype = j['accessors'][ai]['type']
            newvals = [arr[v] for v in order]
            attrs[aname] = acc_new(j, bin_, ctype, atype, newvals,
                                   target=34962)
        newidx = [remap[v] for t in triset for v in t]
        idxacc = acc_new(j, bin_, 5125, 'SCALAR', [(v,) for v in newidx], target=34963)
        return {'attributes': attrs, 'indices': idxacc,
                'material': pr.get('material', 0), 'mode': pr.get('mode', 4)}

    pa = build(A)
    pb = build(B)
    for p in (pa, pb):
        if 'material' not in p:
            p['material'] = pr.get('material', 0)
    mesh['primitives'][prim_i] = pa
    mesh['primitives'].insert(prim_i + 1, pb)
    return prim_i, prim_i + 1


def drop_primitive(j, mesh_i, prim_i):
    j['meshes'][mesh_i]['primitives'].pop(prim_i)