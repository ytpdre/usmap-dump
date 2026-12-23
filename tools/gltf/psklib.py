"""PSK/PSKX + PSA 解析库（零依赖），用于转换为 glTF/GLB。"""
import struct

class Reader:
    def __init__(self, data):
        self.d = data
        self.o = 0
    def u8(self):
        v = self.d[self.o]; self.o += 1; return v
    def u16(self):
        v = struct.unpack_from('<H', self.d, self.o)[0]; self.o += 2; return v
    def i16(self):
        v = struct.unpack_from('<h', self.d, self.o)[0]; self.o += 2; return v
    def u32(self):
        v = struct.unpack_from('<I', self.d, self.o)[0]; self.o += 4; return v
    def i32(self):
        v = struct.unpack_from('<i', self.d, self.o)[0]; self.o += 4; return v
    def f32(self):
        v = struct.unpack_from('<f', self.d, self.o)[0]; self.o += 4; return v
    def f32n(self, n):
        v = struct.unpack_from('<%df' % n, self.d, self.o); self.o += 4*n; return v
    def raw(self, n):
        v = self.d[self.o:self.o+n]; self.o += n; return v
    def skip(self, n):
        self.o += n


def read_chunks(data):
    """返回 [(name, dataSize, dataCount, dataStart)]"""
    out = []
    o = 0
    n = len(data)
    while o + 32 <= n:
        h = data[o:o+32]
        name = h[:20].rstrip(b'\x00').decode('latin1')
        t, sz, cnt = struct.unpack_from('<iii', h, 20)
        start = o + 32
        out.append((name, sz, cnt, start))
        o = start + sz * cnt
    return out


def _chunk(data, chunks, names):
    for nm, sz, cnt, st in chunks:
        if nm in names:
            return sz, cnt, st
    return None


def parse_psk(path):
    data = open(path, 'rb').read()
    ch = read_chunks(data)
    names = [c[0] for c in ch]

    # 1) 点
    hit0 = _chunk(data, ch, ('PNTS0000',))
    if hit0 is None:
        # 仅骨架的 pskx（如 *_Skeleton.pskx）没有顶点 chunk，返回空几何
        cnt = 0
        st = 0
    else:
        sz, cnt, st = hit0
    pts = list(struct.unpack_from('<%df' % (cnt*3), data, st)) if cnt > 0 else []
    npoints = cnt

    # 2) wedges (UV) —— 布局随导出器不同，用打分挑最自洽的一种
    hit = _chunk(data, ch, ('VTXW0000', 'VTXW3200'))
    wedges = []  # (point_index, u, v)
    if hit:
        vsz, vcnt, vst = hit
        if vsz == 16:
            # VVertex = int32 PointIndex + float U + float V + u8 Mat + u8 Res + u16 Pad
            cands = [('<I', 0, 4), ('<H', 0, 4), ('<I', 0, 8), ('<I', 4, 8)]
        elif vsz == 20:
            cands = [('<I', 0, 8), ('<I', 0, 4), ('<I', 4, 8), ('<H', 0, 4)]
        else:
            cands = [('<I', 0, 8), ('<H', 0, 4), ('<I', 0, 4)]

        def score(fmt, po, uo, probe=4000):
            ok = 0
            n = min(vcnt, probe)
            vs = []
            for i in range(n):
                o = vst + i * vsz
                try:
                    pidx = struct.unpack_from(fmt, data, o + po)[0]
                    u, v = struct.unpack_from('<ff', data, o + uo)
                except struct.error:
                    break
                if 0 <= pidx < npoints and -2.0 <= u <= 3.0 and -2.0 <= v <= 3.0:
                    ok += 1
                vs.append(round(v, 3))
            ratio = ok / max(1, n)
            variety = len(set(vs)) / max(1, len(vs))
            return ratio + 0.3 * variety

        prefer32 = npoints > 65535

        def key(c):
            is32 = 1 if struct.calcsize(c[0]) == 4 else 0
            return ((1 if (prefer32 and is32) else 0), score(*c))

        best = max(cands, key=key)
        fmt, po, uo = best
        for i in range(vcnt):
            o = vst + i * vsz
            pidx = struct.unpack_from(fmt, data, o + po)[0]
            u, v = struct.unpack_from('<ff', data, o + uo)
            wedges.append((pidx, u, v))
        vtx_name = 'VTXW.%d.%d' % (po, uo)
    else:
        wedges = [(i, 0.0, 0.0) for i in range(npoints)]

    # 3) 面
    hit = _chunk(data, ch, ('FACE0000', 'FACE3200'))
    faces = []
    if hit:
        fsz, fcnt, fst = hit
        if fsz == 12:
            for i in range(fcnt):
                o = fst + i*12
                w0, w1, w2, mat, aux = struct.unpack_from('<HHHB B', data, o)
                faces.append((w0, w1, w2, mat))
        else:  # 18
            for i in range(fcnt):
                o = fst + i*18
                w0, w1, w2 = struct.unpack_from('<III', data, o)
                mat, aux = struct.unpack_from('<BB', data, o+12)
                faces.append((w0, w1, w2, mat))

    # 4) 材质
    hit = _chunk(data, ch, ('MATT0000',))
    mats = []
    if hit:
        msz, mcnt, mst = hit
        for i in range(mcnt):
            o = mst + i*msz
            name = data[o:o+64].split(b'\x00')[0].decode('latin1', 'ignore')
            tex = data[o+64:o+64+64] if msz >= 128 else b''
            tname = tex.split(b'\x00')[0].decode('latin1', 'ignore') if tex else ''
            mats.append((name, tname))

    # 5) 法线
    hit = _chunk(data, ch, ('VTXNORMS',))
    normals = []
    if hit:
        nsz, ncnt, nst = hit
        normals = list(struct.unpack_from('<%df' % (ncnt*3), data, nst))

    # 6) 权重
    hit = _chunk(data, ch, ('RAWWEIGHTS', 'RAWW0000'))
    weights = []  # (point, bone, weight)
    if hit:
        wsz, wcnt, wst = hit
        for i in range(wcnt):
            o = wst + i*wsz
            if wsz == 12:
                w, pidx, bidx = struct.unpack_from('<fII', data, o)
            else:
                w, pidx, bidx = struct.unpack_from('<fHH', data, o)
            weights.append((pidx, bidx, w))

    # 7) 骨骼
    hit = _chunk(data, ch, ('REFSKELT',))
    bones = []
    if hit:
        bsz, bcnt, bst = hit
        for i in range(bcnt):
            o = bst + i*bsz
            name = data[o:o+64].split(b'\x00')[0].decode('latin1', 'ignore')
            # CUE4Parse 导出布局: name[64] pad[4] nchild[4] parent[4] quat[16] pos[12] len[12] pad[4]
            nchild = struct.unpack_from('<i', data, o+68)[0]
            parent = struct.unpack_from('<i', data, o+72)[0]
            qx, qy, qz, qw = struct.unpack_from('<4f', data, o+76)
            px, py, pz = struct.unpack_from('<3f', data, o+92)
            bones.append(dict(name=name, rot=(qx, qy, qz, qw), pos=(px, py, pz),
                              scale=(1.0, 1.0, 1.0), parent=parent, nchild=nchild))

    return dict(points=pts, npoints=npoints, wedges=wedges, faces=faces,
                materials=mats, normals=normals, weights=weights, bones=bones,
                chunks=ch)
