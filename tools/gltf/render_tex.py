"""零依赖 GLB 纹理软光栅渲染（验证贴图绑定是否正确）。

用法: python3 render_tex.py model.glb out.png [width] [height] [yaw_deg]

支持 POSITION / NORMAL / TEXCOORD_0 / indices / material(baseColorTexture|baseColorFactor)
PNG 贴图解码支持 8bit RGB/RGBA（无隔行）。
"""
import json
import math
import struct
import sys
import zlib

# ---------- PNG ----------
def png_decode(data):
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    off = 8
    w = h = bitd = ct = None
    idat = bytearray()
    plte = None
    trns = None
    while off < len(data):
        ln = struct.unpack_from('>I', data, off)[0]
        typ = data[off + 4:off + 8]
        body = data[off + 8:off + 8 + ln]
        off += 12 + ln
        if typ == b'IHDR':
            w, h, bitd, ct, comp, filt, inter = struct.unpack('>IIBBBBB', body)
            assert bitd == 8 and inter == 0, 'unsupported png'
        elif typ == b'PLTE':
            plte = body
        elif typ == b'tRNS':
            trns = body
        elif typ == b'IDAT':
            idat += body
        elif typ == b'IEND':
            break
    raw = zlib.decompress(bytes(idat))
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    stride = w * ch
    out = bytearray(w * h * 4)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]
        p += 1
        line = bytearray(raw[p:p + stride])
        p += stride
        if f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b = prev[i]
                c = prev[i - ch] if i >= ch else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        row = y * w * 4
        if ch == 4:
            out[row:row + w * 4] = line
        elif ch == 3:
            for x in range(w):
                out[row + x * 4:row + x * 4 + 3] = line[x * 3:x * 3 + 3]
                out[row + x * 4 + 3] = 255
        elif ch == 1:
            if ct == 3 and plte:
                for x in range(w):
                    i = line[x] * 3
                    out[row + x * 4:row + x * 4 + 3] = plte[i:i + 3]
                    out[row + x * 4 + 3] = 255
            else:
                for x in range(w):
                    v = line[x]
                    out[row + x * 4] = out[row + x * 4 + 1] = out[row + x * 4 + 2] = v
                    out[row + x * 4 + 3] = 255
        prev = line
    return w, h, out


def png_encode(path, w, h, rgba):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        raw += rgba[y * w * 4:(y + 1) * w * 4]

    def chunk(t, b):
        return struct.pack('>I', len(b)) + t + b + struct.pack('>I', zlib.crc32(t + b) & 0xffffffff)

    out = b'\x89PNG\r\n\x1a\n'
    out += chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
    out += chunk(b'IDAT', zlib.compress(bytes(raw), 6))
    out += chunk(b'IEND', b'')
    open(path, 'wb').write(out)


# ---------- GLB ----------
CT = {5120: ('b', 1), 5121: ('B', 1), 5122: ('h', 2), 5123: ('H', 2), 5125: ('I', 4), 5126: ('f', 4)}
NC = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def load_glb(path):
    d = open(path, 'rb').read()
    n = struct.unpack_from('<I', d, 12)[0]
    j = json.loads(d[20:20 + n])
    off = 20 + n
    blen, btyp = struct.unpack_from('<II', d, off)
    bin_ = d[off + 8:off + 8 + blen]
    return j, bin_


def img_decode(raw):
    """优先 Pillow（支持 webp），否则内置 PNG 解码。"""
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(raw)).convert('RGBA')
        return im.width, im.height, bytearray(im.tobytes())
    except Exception:
        return png_decode(raw)


def read_acc(j, bin_, idx):
    a = j['accessors'][idx]
    v = j['bufferViews'][a['bufferView']]
    fmt, sz = CT[a['componentType']]
    ncomp = NC[a['type']]
    stride = v.get('byteStride') or sz * ncomp
    start = v.get('byteOffset', 0) + a.get('byteOffset', 0)
    out = []
    for i in range(a['count']):
        o = start + i * stride
        out.append(struct.unpack_from('<' + fmt * ncomp, bin_, o))
    return out


def render(glb, out, W=520, H=680, yaw=25.0, pitch=-8.0):
    j, bin_ = load_glb(glb)
    imgs = []
    for im in j.get('images', []):
        bv = j['bufferViews'][im['bufferView']]
        raw = bin_[bv.get('byteOffset', 0):bv.get('byteOffset', 0) + bv['byteLength']]
        try:
            imgs.append(img_decode(raw))
        except Exception:
            imgs.append(None)

    # 收集顶点与三角
    tris = []          # (pos3 x3, uv3 x3, mat_index)
    for mesh in j['meshes']:
        for pr in mesh['primitives']:
            attrs = pr['attributes']
            pos = read_acc(j, bin_, attrs['POSITION'])
            uv = read_acc(j, bin_, attrs['TEXCOORD_0']) if 'TEXCOORD_0' in attrs else None
            idx = [t[0] for t in read_acc(j, bin_, pr['indices'])] if 'indices' in pr else list(range(len(pos)))
            mi = pr.get('material', -1)
            for k in range(0, len(idx) - 2, 3):
                a, b, c = idx[k], idx[k + 1], idx[k + 2]
                pts = [pos[a], pos[b], pos[c]]
                uvs = [uv[a], uv[b], uv[c]] if uv else [(0, 0)] * 3
                tris.append((pts, uvs, mi))

    # 材质颜色 / 贴图
    def mat_of(mi):
        if mi < 0 or mi >= len(j.get('materials', [])):
            return (0.7, 0.7, 0.7), None
        m = j['materials'][mi]
        pbr = m.get('pbrMetallicRoughness', {})
        col = pbr.get('baseColorFactor', [0.8, 0.8, 0.8, 1.0])[:3]
        tex = None
        if 'baseColorTexture' in pbr:
            ti = pbr['baseColorTexture']['index']
            si = j['textures'][ti]['source']
            tex = imgs[si] if si < len(imgs) else None
        return col, tex

    # 视角
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    allp = [p for t in tris for p in t[0]]
    if not allp:
        return False
    minx = min(p[0] for p in allp); maxx = max(p[0] for p in allp)
    miny = min(p[1] for p in allp); maxy = max(p[1] for p in allp)
    minz = min(p[2] for p in allp); maxz = max(p[2] for p in allp)
    cx, cyy, cz = (minx + maxx) / 2, (miny + maxy) / 2, (minz + maxz) / 2
    scale = 0.92 * min(W / max(1e-6, (maxx - minx)), H / max(1e-6, (maxy - miny)))

    zbuf = [-1e18] * (W * H)
    color = bytearray(W * H * 4)
    for i in range(W * H):
        color[i * 4 + 3] = 255

    lx, ly, lz = 0.4, 0.75, 0.55
    ll = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / ll, ly / ll, lz / ll

    def project(p):
        x, y, z = p[0] - cx, p[1] - cyy, p[2] - cz
        # yaw around Y
        x1 = x * cy + z * sy
        z1 = -x * sy + z * cy
        # pitch around X
        y2 = y * cp - z1 * sp
        z2 = y * sp + z1 * cp
        return (W / 2 + x1 * scale, H / 2 - y2 * scale, z2)

    for pts, uvs, mi in tris:
        col, tex = mat_of(mi)
        P = [project(p) for p in pts]
        # 法线用于简易光照
        ax, ay, az = pts[0]; bx, by, bz = pts[1]; cx2, cy2, cz2 = pts[2]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx2 - ax, cy2 - ay, cz2 - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        shade = abs(nx / nl * lx + ny / nl * ly + nz / nl * lz)
        shade = 0.35 + 0.65 * shade
        x0, y0, z0 = P[0]; x1_, y1_, z1_ = P[1]; x2_, y2_, z2_ = P[2]
        minX = max(0, int(min(x0, x1_, x2_))); maxX = min(W - 1, int(max(x0, x1_, x2_)) + 1)
        minY = max(0, int(min(y0, y1_, y2_))); maxY = min(H - 1, int(max(y0, y1_, y2_)) + 1)
        den = (y1_ - y2_) * (x0 - x2_) + (x2_ - x1_) * (y0 - y2_)
        if abs(den) < 1e-9:
            continue
        for py in range(minY, maxY + 1):
            for px in range(minX, maxX + 1):
                w0 = ((y1_ - y2_) * (px - x2_) + (x2_ - x1_) * (py - y2_)) / den
                w1 = ((y2_ - y0) * (px - x2_) + (x0 - x2_) * (py - y2_)) / den
                w2 = 1 - w0 - w1
                if w0 < -1e-4 or w1 < -1e-4 or w2 < -1e-4:
                    continue
                dep = w0 * z0 + w1 * z1_ + w2 * z2_
                o = py * W + px
                if dep <= zbuf[o]:
                    continue
                r, g, b = col
                if tex:
                    tw, th, tdata = tex
                    u = w0 * uvs[0][0] + w1 * uvs[1][0] + w2 * uvs[2][0]
                    v = w0 * uvs[0][1] + w1 * uvs[1][1] + w2 * uvs[2][1]
                    tx = int((u % 1.0) * (tw - 1)); ty = int((v % 1.0) * (th - 1))
                    ti = (ty * tw + tx) * 4
                    r = tdata[ti] / 255.0; g = tdata[ti + 1] / 255.0; b = tdata[ti + 2] / 255.0
                    if tdata[ti + 3] < 128:
                        continue
                zbuf[o] = dep
                color[o * 4] = min(255, int(r * shade * 255))
                color[o * 4 + 1] = min(255, int(g * shade * 255))
                color[o * 4 + 2] = min(255, int(b * shade * 255))
    png_encode(out, W, H, color)
    return True


if __name__ == '__main__':
    glb = sys.argv[1]
    out = sys.argv[2]
    W = int(sys.argv[3]) if len(sys.argv) > 3 else 520
    H = int(sys.argv[4]) if len(sys.argv) > 4 else 680
    yaw = float(sys.argv[5]) if len(sys.argv) > 5 else 25.0
    ok = render(glb, out, W, H, yaw)
    print(out, 'ok' if ok else 'empty')
