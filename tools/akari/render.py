"""Software rasterizer with baseColorTexture sampling (v3 preview).

Reads a GLB produced by glb_export3.py, rasterizes each primitive and samples
its pbrMetallicRoughness.baseColorTexture via interpolated UVs.
Run with Python 3.13 (Pillow).
"""
import sys, json, struct, math, io
from PIL import Image


def load_glb(path):
    data = open(path, 'rb').read()
    magic, ver, total = struct.unpack_from('<III', data, 0)
    assert magic == 0x46546C67, 'not a glb'
    off = 12
    js, bin_ = None, b''
    while off < total:
        clen, ctype = struct.unpack_from('<II', data, off)
        chunk = data[off + 8:off + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode('utf-8'))
        elif ctype == 0x004E4942:
            bin_ = chunk
        off += 8 + clen
    return js, bin_


FMTS = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NCOMP = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4}


def read_acc(g, bin_, idx):
    a = g['accessors'][idx]
    bv = g['bufferViews'][a['bufferView']]
    fmt, sz = FMTS[a['componentType']]
    n = NCOMP[a['type']]
    base = bv.get('byteOffset', 0) + a.get('byteOffset', 0)
    stride = bv.get('byteStride') or sz * n
    out = []
    for i in range(a['count']):
        o = base + i * stride
        vals = struct.unpack_from('<' + fmt * n, bin_, o)
        out.append(vals if n > 1 else (vals[0],))
    return out


def img_of(g, bin_, mat):
    """Return PIL image for the material's baseColorTexture, else None."""
    tex = (mat or {}).get('pbrMetallicRoughness', {}).get('baseColorTexture')
    if not tex:
        return None
    ti = tex['index']
    if ti >= len(g.get('textures') or []):
        return None
    src = g['textures'][ti]['source']
    bv = g['bufferViews'][g['images'][src]['bufferView']]
    raw = bin_[bv.get('byteOffset', 0): bv.get('byteOffset', 0) + bv['byteLength']]
    return Image.open(io.BytesIO(raw)).convert('RGB')


def render(glb_path, png_path, W=760, H=1040, yaw=25.0, pitch=8.0, mask_mode=False):
    g, bin_ = load_glb(glb_path)
    mats = g.get('materials') or []
    tris = []
    allpos = []
    for mesh in g['meshes']:
        for p in mesh['primitives']:
            if 'POSITION' not in p['attributes'] or 'indices' not in p:
                continue
            pos = read_acc(g, bin_, p['attributes']['POSITION'])
            uv = read_acc(g, bin_, p['attributes']['TEXCOORD_0']) if 'TEXCOORD_0' in p['attributes'] else None
            idx = [i[0] for i in read_acc(g, bin_, p['indices'])]
            mi = p.get('material', 0)
            mat = mats[mi] if mi < len(mats) else None
            tex = img_of(g, bin_, mat) if not mask_mode else None
            mcolor = (0.78, 0.72, 0.68)
            if mat:
                f = mat.get('pbrMetallicRoughness', {}).get('baseColorFactor')
                if f and not tex:
                    mcolor = tuple(f[:3])
            for i in range(0, len(idx) - 2, 3):
                a, b, c = idx[i], idx[i + 1], idx[i + 2]
                if max(a, b, c) >= len(pos):
                    continue
                ta = tb = tc = None
                if tex is not None and uv is not None and max(a, b, c) < len(uv):
                    ta, tb, tc = uv[a], uv[b], uv[c]
                tris.append((pos[a], pos[b], pos[c], mcolor, tex, ta, tb, tc))
                allpos.extend([pos[a], pos[b], pos[c]])
    if not tris:
        raise SystemExit('no triangles')
    xs = [p[0] for p in allpos]
    ys = [p[1] for p in allpos]
    zs = [p[2] for p in allpos]
    cx = (min(xs) + max(xs)) / 2
    cy = (min(ys) + max(ys)) / 2
    cz = (min(zs) + max(zs)) / 2
    ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) or 1.0
    scale = min(W, H) * 0.92 / ext
    ya = math.radians(yaw)
    pa = math.radians(pitch)
    cy_, sy_ = math.cos(ya), math.sin(ya)
    cp, sp = math.cos(pa), math.sin(pa)

    def project(p):
        x, y, z = p[0] - cx, p[1] - cy, p[2] - cz
        x1 = cy_ * x + sy_ * z
        z1 = -sy_ * x + cy_ * z
        y1 = cp * y - sp * z1
        z2 = sp * y + cp * z1
        return x1, y1, z2

    zbuf = [[-1e30] * W for _ in range(H)]
    buf = [bytearray(b'\x1a\x1c\x20' * W) for _ in range(H)]
    light = (0.35, 0.75, 0.55)
    ll = math.sqrt(sum(c * c for c in light)) or 1.0
    light = tuple(c / ll for c in light)
    npix = 0
    for (pa_, pb_, pc_, col, tex, ta, tb, tc) in tris:
        A = project(pa_)
        B = project(pb_)
        C = project(pc_)
        ax, ay = A[0] * scale + W / 2, H / 2 - A[1] * scale
        bx, by = B[0] * scale + W / 2, H / 2 - B[1] * scale
        cx2, cy2 = C[0] * scale + W / 2, H / 2 - C[1] * scale
        ux, uy, uz = B[0] - A[0], B[1] - A[1], B[2] - A[2]
        vx, vy, vz = C[0] - A[0], C[1] - A[1], C[2] - A[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        nx, ny, nz = nx / nl, ny / nl, nz / nl
        if nz < 0:
            nx, ny, nz = -nx, -ny, -nz
        diff = max(0.0, nx * light[0] + ny * light[1] + nz * light[2])
        shade = 0.35 + 0.65 * diff
        tw = th = 0
        tpx = None
        if tex is not None:
            tw, th = tex.size
            tpx = tex.load()
        minx = max(0, int(min(ax, bx, cx2)))
        maxx = min(W - 1, int(max(ax, bx, cx2)) + 1)
        miny = max(0, int(min(ay, by, cy2)))
        maxy = min(H - 1, int(max(ay, by, cy2)) + 1)
        if minx > maxx or miny > maxy:
            continue
        den = (by - cy2) * (ax - cx2) + (cx2 - bx) * (ay - cy2)
        if abs(den) < 1e-12:
            continue
        for yy in range(miny, maxy + 1):
            row = buf[yy]
            zrow = zbuf[yy]
            for xx in range(minx, maxx + 1):
                w0 = ((by - cy2) * (xx - cx2) + (cx2 - bx) * (yy - cy2)) / den
                w1 = ((cy2 - ay) * (xx - cx2) + (ax - cx2) * (yy - cy2)) / den
                w2 = 1.0 - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                z = w0 * A[2] + w1 * B[2] + w2 * C[2]
                if z <= zrow[xx]:
                    continue
                zrow[xx] = z
                if tpx is not None and ta is not None:
                    u = w0 * ta[0] + w1 * tb[0] + w2 * tc[0]
                    v = w0 * ta[1] + w1 * tb[1] + w2 * tc[1]
                    tx = int((u % 1.0) * (tw - 1))
                    ty = int(((1.0 - v) % 1.0) * (th - 1))
                    r0, g0, b0 = tpx[tx, ty]
                    r = min(255, int(r0 * shade))
                    gg = min(255, int(g0 * shade))
                    bb = min(255, int(b0 * shade))
                else:
                    r = min(255, int(col[0] * 255 * shade))
                    gg = min(255, int(col[1] * 255 * shade))
                    bb = min(255, int(col[2] * 255 * shade))
                row[xx * 3:xx * 3 + 3] = bytes((r, gg, bb))
                npix += 1
    im = Image.frombytes('RGB', (W, H), b''.join(bytes(r) for r in buf))
    im.save(png_path)
    return len(tris), npix


if __name__ == '__main__':
    args = sys.argv[1:]
    yaw = float(args[2]) if len(args) > 2 else 25.0
    n, npix = render(args[0], args[1], yaw=yaw)
    print('tris', n, 'pixels', npix)
