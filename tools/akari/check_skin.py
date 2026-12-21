"""Validate skinning in a GLB: joint refs, IBM consistency, weight sums, joint/mesh fit."""
import sys, json, struct
import numpy as np

FMTS = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NCOMP = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def load(path):
    data = open(path, 'rb').read()
    magic, ver, total = struct.unpack_from('<III', data, 0)
    assert magic == 0x46546C67
    off, js, bin_ = 12, None, b''
    while off < total:
        clen, ctype = struct.unpack_from('<II', data, off)
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode('utf-8'))
        elif ctype == 0x004E4942:
            bin_ = chunk
        off += 8 + clen
    return js, bin_


def read_acc(js, bin_, idx):
    a = js['accessors'][idx]
    bv = js['bufferViews'][a['bufferView']]
    fmt, sz = FMTS[a['componentType']]
    n = NCOMP[a['type']]
    off = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    stride = bv.get('byteStride') or sz * n
    out = []
    for i in range(a['count']):
        base = off + i * stride
        out.append(struct.unpack_from('<' + fmt * n, bin_, base))
    return out


def node_matrix(node):
    if 'matrix' in node:
        return np.array(node['matrix'], float).reshape(4, 4).T
    m = np.eye(4)
    if 'scale' in node:
        m = m @ np.diag(list(node['scale']) + [1.0])
    if 'rotation' in node:
        x, y, z, w = node['rotation']
        r = np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0],
            [0, 0, 0, 1]])
        m = m @ r
    if 'translation' in node:
        t = np.eye(4)
        t[:3, 3] = node['translation']
        m = m @ t
    return m


def world_matrices(js):
    parent = {}
    for i, n in enumerate(js['nodes']):
        for c in n.get('children') or []:
            parent[c] = i
    cache = {}

    def world(i):
        if i in cache:
            return cache[i]
        m = node_matrix(js['nodes'][i])
        p = parent.get(i)
        cache[i] = m if p is None else world(p) @ m
        return cache[i]

    return {i: world(i) for i in range(len(js['nodes']))}


def check(path):
    js, bin_ = load(path)
    errs, info = [], {}
    W = world_matrices(js)
    skins = js.get('skins') or []
    info['skins'] = len(skins)
    info['meshnodes'] = sum(1 for n in js['nodes'] if 'mesh' in n)
    max_ibm_err = 0.0
    max_wsum_err = 0.0
    joint_out = 0
    for si, sk in enumerate(skins):
        joints = sk['joints']
        if 'inverseBindMatrices' not in sk:
            errs.append('skin %d missing IBM' % si)
            continue
        ibms = read_acc(js, bin_, sk['inverseBindMatrices'])
        if len(ibms) != len(joints):
            errs.append('skin %d ibm count %d != joints %d' % (si, len(ibms), len(joints)))
        for k, (jn, ib) in enumerate(zip(joints, ibms)):
            if jn >= len(js['nodes']):
                joint_out += 1
                continue
            M = np.array(ib, float).reshape(4, 4).T
            err = float(np.abs(W[jn] @ M - np.eye(4)).max())
            max_ibm_err = max(max_ibm_err, err)
    info['max_world_times_ibm_error'] = round(max_ibm_err, 6)
    info['joint_index_out_of_range'] = joint_out

    # per-primitive JOINTS/WEIGHTS sanity
    jmax = 0
    for n in js['nodes']:
        if 'mesh' not in n or 'skin' not in n:
            continue
        njoints = len(skins[n['skin']]['joints'])
        for prim in js['meshes'][n['mesh']]['primitives']:
            att = prim['attributes']
            if 'JOINTS_0' not in att or 'WEIGHTS_0' not in att:
                errs.append('primitive missing skin attrs')
                continue
            J = read_acc(js, bin_, att['JOINTS_0'])
            Wt = read_acc(js, bin_, att['WEIGHTS_0'])
            if len(J) != len(Wt):
                errs.append('joints/weights count mismatch')
            for j, w in zip(J, Wt):
                jmax = max(jmax, max(j))
                max_wsum_err = max(max_wsum_err, abs(sum(w) - 1.0))
    info['max_joint_value'] = jmax
    info['max_weight_sum_error'] = round(max_wsum_err, 6)

    # joint positions vs mesh bbox
    import itertools
    prim_pos = []
    for n in js['nodes']:
        if 'mesh' not in n:
            continue
        for prim in js['meshes'][n['mesh']]['primitives']:
            a = js['accessors'][prim['attributes']['POSITION']]
            prim_pos.append((a['min'], a['max']))
    if prim_pos:
        lo = np.array([min(p[0][i] for p in prim_pos) for i in range(3)])
        hi = np.array([max(p[1][i] for p in prim_pos) for i in range(3)])
        jpos = np.array([W[j][:3, 3] for sk in skins for j in sk['joints']])
        inside = np.all((jpos >= lo - 0.5) & (jpos <= hi + 0.5), axis=1)
        info['mesh_bbox'] = [lo.round(3).tolist(), hi.round(3).tolist()]
        info['joints_within_bbox_margin'] = '%d/%d' % (int(inside.sum()), len(jpos))
    return errs, info


if __name__ == '__main__':
    for p in sys.argv[1:]:
        errs, info = check(p)
        print(p.split('/')[-1])
        print('  ', json.dumps(info, ensure_ascii=False))
        print('   errors:', errs if errs else 'none')
