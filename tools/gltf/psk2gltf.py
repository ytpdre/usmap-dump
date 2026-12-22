"""PSK/PSKX -> GLB 转换（零依赖），保留骨骼蒙皮，可选贴图。"""
import struct, json, os, math
import psklib

# ---------- 基础工具 ----------
def quat_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw*bx + ax*bw + ay*bz - az*by,
        aw*by - ax*bz + ay*bw + az*bx,
        aw*bz + ax*by - ay*bx + az*bw,
        aw*bw - ax*bx - ay*by - az*bz,
    )

def quat_to_mat(q):
    x, y, z, w = q
    xx, yy, zz = x*x, y*y, z*z
    xy, xz, yz = x*y, x*z, y*z
    wx, wy, wz = w*x, w*y, w*z
    return [
        [1-2*(yy+zz), 2*(xy-wz),   2*(xz+wy)],
        [2*(xy+wz),   1-2*(xx+zz), 2*(yz-wx)],
        [2*(xz-wy),   2*(yz+wx),   1-2*(xx+yy)],
    ]

def trs_matrix(t, q):
    m = quat_to_mat(q)
    return [
        [m[0][0], m[0][1], m[0][2], t[0]],
        [m[1][0], m[1][1], m[1][2], t[1]],
        [m[2][0], m[2][1], m[2][2], t[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]

def mat_mul(a, b):
    out = [[0.0]*4 for _ in range(4)]
    for i in range(4):
        for j in range(4):
            s = 0.0
            for k in range(4):
                s += a[i][k]*b[k][j]
            out[i][j] = s
    return out

def mat_inv(m):
    # 通用 4x4 求逆（高斯-约当）
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(4)] for i, row in enumerate(m)]
    for i in range(4):
        p = max(range(i, 4), key=lambda r: abs(a[r][i]))
        if abs(a[p][i]) < 1e-12:
            return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]
        a[i], a[p] = a[p], a[i]
        d = a[i][i]
        a[i] = [v/d for v in a[i]]
        for r in range(4):
            if r != i and abs(a[r][i]) > 0:
                f = a[r][i]
                a[r] = [vr - f*vi for vr, vi in zip(a[r], a[i])]
    return [row[4:] for row in a]


class Buf:
    def __init__(self):
        self.b = bytearray()
        self.views = []
        self.accessors = []
    def add(self, data, target=None, stride=None):
        while len(self.b) % 4:
            self.b.append(0)
        off = len(self.b)
        self.b += data
        v = {'buffer': 0, 'byteOffset': off, 'byteLength': len(data)}
        if target:
            v['target'] = target
        if stride:
            v['byteStride'] = stride
        self.views.append(v)
        return len(self.views) - 1
    def acc(self, view, ctype, count, atype, mn=None, mx=None, normalized=False):
        a = {'bufferView': view, 'componentType': ctype, 'count': count, 'type': atype}
        if mn is not None:
            a['min'] = mn
            a['max'] = mx
        if normalized:
            a['normalized'] = True
        self.accessors.append(a)
        return len(self.accessors) - 1


CT = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}


def build_glb(psk, resolver=None, name='mesh', max_infl=4):
    """返回 GLB 字节。resolver(材质名) -> {'tex': (bytes,mime)|None, 'color': [r,g,b], 'alpha': str}"""
    pts = psk['points']
    wedges = psk['wedges']
    faces = psk['faces']
    normals = psk['normals']
    weights = psk['weights']
    bones = psk['bones']
    mats = psk['materials']

    nb = len(bones)
    # --- 顶点按 wedge 展开 ---
    vsrc = {}  # point -> list of wedge idx
    for wi, (pidx, u, v) in enumerate(wedges):
        vsrc.setdefault(pidx, []).append(wi)

    # 每 point 的 top4 骨骼权重
    pw = {}
    for pidx, bidx, w in weights:
        pw.setdefault(pidx, []).append((w, bidx))
    pw4 = {}
    for pidx, lst in pw.items():
        lst.sort(reverse=True)
        lst = lst[:max_infl]
        tot = sum(w for w, _ in lst) or 1.0
        pw4[pidx] = ([(b, w/tot) for w, b in lst])

    positions = []
    normals_out = []
    uvs = []
    joints = []
    wts = []
    has_norm = len(normals) >= len(pts)

    for wi, (pidx, u, v) in enumerate(wedges):
        px, py, pz = pts[pidx*3:pidx*3+3]
        positions.append((px, py, pz))
        if has_norm:
            nx, ny, nz = normals[pidx*3:pidx*3+3]
        else:
            nx, ny, nz = 0.0, 0.0, 1.0
        normals_out.append((nx, ny, nz))
        uvs.append((u, v))
        inf = pw4.get(pidx, [])
        js = [0, 0, 0, 0]
        ws = [0.0, 0.0, 0.0, 0.0]
        for k, (b, w) in enumerate(inf[:max_infl]):
            js[k] = b
            ws[k] = w
        if not inf:
            ws[0] = 1.0
        joints.append(tuple(js))
        wts.append(tuple(ws))

    # --- 按材质分组索引 ---
    by_mat = {}
    for w0, w1, w2, mi in faces:
        by_mat.setdefault(mi, []).append((w0, w1, w2))

    buf = Buf()

    # POSITION
    pos_flat = [c for p in positions for c in p]
    pv = buf.add(struct.pack('<%df' % len(pos_flat), *pos_flat), target=34962)
    mn = [min(p[i] for p in positions) for i in range(3)]
    mx = [max(p[i] for p in positions) for i in range(3)]
    pos_acc = buf.acc(pv, 5126, len(positions), 'VEC3', mn, mx)

    # NORMAL
    nv = buf.add(struct.pack('<%df' % (len(normals_out)*3), *[c for n in normals_out for c in n]), target=34962)
    nrm_acc = buf.acc(nv, 5126, len(normals_out), 'VEC3')

    # TEXCOORD_0
    tv = buf.add(struct.pack('<%df' % (len(uvs)*2), *[c for t in uvs for c in t]), target=34962)
    uv_acc = buf.acc(tv, 5126, len(uvs), 'VEC2')

    # JOINTS_0 / WEIGHTS_0
    if nb <= 256:
        jv = buf.add(struct.pack('<%dB' % (len(joints)*4), *[c for j in joints for c in j]), target=34962)
        j_acc = buf.acc(jv, 5121, len(joints), 'VEC4')
    else:
        jv = buf.add(struct.pack('<%dH' % (len(joints)*4), *[c for j in joints for c in j]), target=34962)
        j_acc = buf.acc(jv, 5123, len(joints), 'VEC4')
    wv = buf.add(struct.pack('<%df' % (len(wts)*4), *[c for w in wts for c in w]), target=34962)
    w_acc = buf.acc(wv, 5126, len(wts), 'VEC4')

    # 索引
    prims = []
    for mi, tris in sorted(by_mat.items()):
        idx = [i for t in tris for i in t]
        if len(idx) < 3:
            continue
        if max(idx) < 65536:
            iv = buf.add(struct.pack('<%dH' % len(idx), *idx), target=34963)
            i_acc = buf.acc(iv, 5123, len(idx), 'SCALAR')
        else:
            iv = buf.add(struct.pack('<%dI' % len(idx), *idx), target=34963)
            i_acc = buf.acc(iv, 5125, len(idx), 'SCALAR')
        mname = mats[mi][0] if mi < len(mats) else 'mat%d' % mi
        prims.append((i_acc, mi, mname))

    # --- 材质 ---
    # resolver(material_name) -> {'tex': (bytes, mime) 或 None, 'color': [r,g,b], 'alpha': 'OPAQUE'|'MASK'}
    gltf_mats = []
    images = []
    textures = []
    mat_bind = []
    for i, (mname, _t) in enumerate(mats):
        spec = {'tex': None, 'color': [0.8, 0.8, 0.8], 'alpha': 'OPAQUE'}
        if resolver is not None and mname:
            try:
                spec = resolver(mname) or spec
            except Exception:
                spec = {'tex': None, 'color': [0.8, 0.8, 0.8], 'alpha': 'OPAQUE'}
        col = list(spec.get('color') or [0.8, 0.8, 0.8])
        m = {'name': mname, 'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 0.75,
                                                     'baseColorFactor': [col[0], col[1], col[2], 1.0]}}
        m['doubleSided'] = True
        tb = spec.get('tex')
        bound = None
        if tb:
            raw, mime = tb
            bv = buf.add(raw)
            images.append({'bufferView': bv, 'mimeType': mime, 'name': mname})
            textures.append({'source': len(images) - 1, 'sampler': 0})
            m['pbrMetallicRoughness']['baseColorTexture'] = {'index': len(textures) - 1}
            m['pbrMetallicRoughness']['baseColorFactor'] = [1.0, 1.0, 1.0, 1.0]
            m['alphaMode'] = spec.get('alpha') or 'OPAQUE'
            if m['alphaMode'] == 'MASK':
                m['alphaCutoff'] = 0.5
            bound = 'tex'
        mat_bind.append({'name': mname, 'bind': bound or 'color'})
        gltf_mats.append(m)

    # --- 骨骼节点 ---
    # 世界矩阵
    world = [None]*nb
    order = sorted(range(nb), key=lambda i: 0)  # 按 parent 链递归
    def get_world(i, stack=()):
        if world[i] is not None:
            return world[i]
        b = bones[i]
        local = trs_matrix(b['pos'], b['rot'])
        p = b['parent']
        if p < 0 or p >= nb or p == i:
            world[i] = local
        else:
            world[i] = mat_mul(get_world(p), local)
        return world[i]
    for i in range(nb):
        get_world(i)

    nodes = []
    # 骨骼节点先占位
    bone_node_ids = []
    for i, b in enumerate(bones):
        nodes.append({'name': b['name'] or ('bone_%d' % i),
                      'translation': list(b['pos']),
                      'rotation': list(b['rot']),
                      'scale': [1.0, 1.0, 1.0]})
        bone_node_ids.append(i)
    for i, b in enumerate(bones):
        p = b['parent']
        if 0 <= p < nb and p != i:
            nodes[p].setdefault('children', []).append(i)

    # inverseBindMatrices
    ibms = []
    for i in range(nb):
        inv = mat_inv(world[i])
        # glTF 列主序
        col = [inv[0][0], inv[1][0], inv[2][0], inv[3][0],
               inv[0][1], inv[1][1], inv[2][1], inv[3][1],
               inv[0][2], inv[1][2], inv[2][2], inv[3][2],
               inv[0][3], inv[1][3], inv[2][3], inv[3][3]]
        ibms.extend(col)
    ibv = buf.add(struct.pack('<%df' % len(ibms), *ibms))
    ib_acc = buf.acc(ibv, 5126, nb, 'MAT4')

    # 根骨骼列表（作为 skin.skeleton 与场景根）
    roots = [i for i, b in enumerate(bones) if b['parent'] < 0 or b['parent'] >= nb]

    # mesh 节点
    mesh_node = len(nodes)
    prim_list = []
    for i_acc, mi, mname in prims:
        prim_list.append({'attributes': {'POSITION': pos_acc, 'NORMAL': nrm_acc,
                                         'TEXCOORD_0': uv_acc, 'JOINTS_0': j_acc, 'WEIGHTS_0': w_acc},
                          'indices': i_acc, 'material': mi})
    nodes.append({'name': name, 'mesh': 0, 'skin': 0})

    gltf = {
        'asset': {'version': '2.0', 'generator': 'marvis-psk2gltf'},
        'scene': 0,
        'scenes': [{'nodes': roots + [mesh_node]}],
        'nodes': nodes,
        'meshes': [{'name': name, 'primitives': prim_list}],
        'skins': [{'name': 'skin', 'joints': bone_node_ids, 'inverseBindMatrices': ib_acc,
                   'skeleton': roots[0] if roots else 0}],
        'materials': gltf_mats,
        'buffers': [{'byteLength': 0}],
        'bufferViews': buf.views,
        'accessors': buf.accessors,
    }
    if images:
        gltf['images'] = images
        gltf['textures'] = textures
        gltf['samplers'] = [{'magFilter': 9729, 'minFilter': 9987, 'wrapS': 10497, 'wrapT': 10497}]

    bin_chunk = bytes(buf.b)
    while len(bin_chunk) % 4:
        bin_chunk += b'\x00'
    gltf['buffers'][0]['byteLength'] = len(bin_chunk)

    js = json.dumps(gltf, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    while len(js) % 4:
        js += b' '

    total = 12 + 8 + len(js) + 8 + len(bin_chunk)
    out = bytearray()
    out += struct.pack('<III', 0x46546C67, 2, total)
    out += struct.pack('<II', len(js), 0x4E4F534A) + js
    out += struct.pack('<II', len(bin_chunk), 0x004E4942) + bin_chunk
    return bytes(out), dict(verts=len(positions), tris=sum(len(t) for t in by_mat.values()),
                            bones=nb, mats=len(gltf_mats), imgs=len(images),
                            tex_mats=sum(1 for b in mat_bind if b['bind'] == 'tex'),
                            mat_bind=mat_bind)


if __name__ == '__main__':
    import sys
    src = sys.argv[1]
    dst = sys.argv[2]
    tex_root = sys.argv[3] if len(sys.argv) > 3 else None
    psk = psklib.parse_psk(src)
    res = None
    if tex_root:
        import matmap
        idx = {}
        for root, _d, files in os.walk(tex_root):
            for f in files:
                idx.setdefault(os.path.splitext(f)[0].lower(), os.path.join(root, f))

        def res(mname, _idx=idx):
            spec = matmap.resolve(mname)
            p = _idx.get((spec['tex'] or '').lower())
            if p:
                mime = 'image/webp' if p.lower().endswith('.webp') else 'image/png'
                spec['tex'] = (open(p, 'rb').read(), mime)
            else:
                spec['tex'] = None
            return spec
    glb, st = build_glb(psk, resolver=res, name=os.path.splitext(os.path.basename(src))[0])
    open(dst, 'wb').write(glb)
    print(dst, len(glb), {k: v for k, v in st.items() if k != 'mat_bind'})
    print('bind', [(b['name'], b['bind']) for b in st['mat_bind']])
