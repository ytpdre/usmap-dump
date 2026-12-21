"""HD2 (Stingray) unit -> GLB exporter (v5): per-mesh skeleton + skin.

Changes vs v4:
  - one skeleton per mesh resource (no cross-mesh merging: same bone name in two
    meshes can carry different bind matrices, merging introduced up to 0.27 error)
  - parent_bone resolved as a local transform index, verified acyclic
  - JOINTS_0 / WEIGHTS_0 + skin with inverseBindMatrices per mesh
  - per-slot texture dump with slot ids, plus a slot classification report
Run with Python 3.13 (texture2ddecoder + Pillow + numpy).
"""
import sys, os, io, json, struct, math
import texture2ddecoder
import numpy as np
from PIL import Image

SRKIT = os.environ.get('SRKIT_PATH') or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '.deps', 'srkit'))
sys.path.insert(0, SRKIT)

from srkit.container.repo import Repository
from srkit.resources.base import get_codec
from srkit.util.ids import NameTable, type_name
from srkit.resources.unit import _decode_component
from srkit.resources.texture import DDS_HEADER_SIZE

C = np.array([[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=float)
CINV = np.linalg.inv(C)


def decode_stream_vertices(gpu, stream, version):
    stride = stream['vertex_stride']
    vbo = stream['vertex_buffer']['offset']
    n = stream['num_vertices']
    out = []
    for i in range(n):
        base = vbo + i * stride
        rec, cur = {}, base
        uvidx = bidx = widx = 0
        for c in stream['components']:
            size = c['size']
            name = c['type_name']
            if name == 'uv':
                name = 'uv%d' % c.get('index', uvidx)
                uvidx += 1
            elif name == 'bone_index':
                name = 'bone_index%d' % bidx
                bidx += 1
            elif name == 'bone_weight':
                name = 'bone_weight%d' % widx
                widx += 1
            try:
                rec[name] = _decode_component(gpu[cur:cur + size], c['format'], version)
            except Exception:
                rec[name] = None
            cur += size
        out.append(rec)
    return out


def _norm(n):
    l = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
    if l < 1e-8:
        return (0.0, 1.0, 0.0)
    return (n[0] / l, n[1] / l, n[2] / l)


def _mat4(vals):
    return np.array(vals, dtype=float).reshape(4, 4)


class Glb:
    def __init__(self, generator='srkit-glb-v5'):
        self.bin = bytearray()
        self.bufferViews = []
        self.accessors = []
        self.meshes = []
        self.nodes = []
        self.materials = []
        self.images = []
        self.samplers = []
        self.textures = []
        self.skins = []
        self.roots = []
        self.generator = generator

    def _pad4(self):
        while len(self.bin) % 4:
            self.bin.append(0)

    def add_view(self, data, target=None):
        self._pad4()
        off = len(self.bin)
        self.bin.extend(data)
        bv = {'buffer': 0, 'byteOffset': off, 'byteLength': len(data)}
        if target:
            bv['target'] = target
        self.bufferViews.append(bv)
        return len(self.bufferViews) - 1

    def add_acc(self, view, ctype, count, typ, mn=None, mx=None):
        a = {'bufferView': view, 'componentType': ctype, 'count': count, 'type': typ}
        if mn is not None:
            a['min'] = mn
            a['max'] = mx
        self.accessors.append(a)
        return len(self.accessors) - 1

    def add_image_png(self, png_bytes, name, sampler=0):
        v = self.add_view(png_bytes)
        self.images.append({'name': name, 'bufferView': v, 'mimeType': 'image/png'})
        self.textures.append({'sampler': sampler, 'source': len(self.images) - 1})
        return len(self.textures) - 1

    def add_sampler(self, wrap=10497):
        self.samplers.append({'magFilter': 9729, 'minFilter': 9987,
                              'wrapS': wrap, 'wrapT': wrap})
        return len(self.samplers) - 1

    def to_bytes(self, name='model'):
        self._pad4()
        gltf = {
            'asset': {'version': '2.0', 'generator': self.generator},
            'scene': 0,
            'scenes': [{'name': name, 'nodes': self.roots}],
            'nodes': self.nodes,
            'meshes': self.meshes,
            'materials': self.materials or [{'name': 'default'}],
            'accessors': self.accessors,
            'bufferViews': self.bufferViews,
            'buffers': [{'byteLength': len(self.bin)}],
        }
        if self.images:
            gltf['images'] = self.images
            gltf['samplers'] = self.samplers
            gltf['textures'] = self.textures
        if self.skins:
            gltf['skins'] = self.skins
        js = json.dumps(gltf, separators=(',', ':')).encode('utf-8')
        while len(js) % 4:
            js += b' '
        bn = bytes(self.bin)
        while len(bn) % 4:
            bn += b'\x00'
        total = 12 + 8 + len(js) + 8 + len(bn)
        out = bytearray(struct.pack('<III', 0x46546C67, 2, total))
        out += struct.pack('<II', len(js), 0x4E4F534A) + js
        out += struct.pack('<II', len(bn), 0x004E4942) + bn
        return bytes(out)


def tex_to_png(ir, dds_payload):
    if not dds_payload or len(dds_payload) <= DDS_HEADER_SIZE:
        return None
    mips = [m for m in ir.get('mipmaps') or [] if m.get('width') and m.get('height')]
    dds = ir.get('dds') or {}
    if dds.get('dxgi_format', ir.get('dxgi_format')) != 98:
        return None
    if dds.get('width') and dds.get('height'):
        w, h = dds['width'], dds['height']
    elif mips:
        w, h = mips[0]['width'], mips[0]['height']
    else:
        return None
    pix = dds_payload[DDS_HEADER_SIZE:]
    need = ((w + 3) // 4) * ((h + 3) // 4) * 16
    if len(pix) < need:
        return None
    rgba = bytearray(texture2ddecoder.decode_bc7(pix[:need], w, h))
    # texture2ddecoder returns BGRA; swap red/blue so PNG/GLB carry true RGBA
    rgba[0::4], rgba[2::4] = rgba[2::4], rgba[0::4]
    img = Image.frombytes('RGBA', (w, h), bytes(rgba))
    buf = io.BytesIO()
    img.save(buf, format='PNG', optimize=True)
    return w, h, buf.getvalue()


def build_texture_table(repo, names):
    table = {}
    for pname in repo.package_names():
        pkg = repo.load_package(pname, load_blobs=True)
        for e in pkg.entries:
            if type_name(e.type_id) != 'texture':
                continue
            try:
                r = get_codec(e.type_id).decode(e, names, None)
            except Exception:
                continue
            got = tex_to_png(r.ir, {p.name: p.data for p in r.payloads}.get('texture.dds'))
            if got:
                w, h, png = got
                table[e.file_id] = {'w': w, 'h': h, 'png': png}
    return table


def classify_slot(ti):
    img = Image.open(io.BytesIO(ti['png'])).convert('RGB')
    px = np.asarray(img, dtype=np.float32).reshape(-1, 3)
    mean, sd = px.mean(axis=0), px.std(axis=0)
    gray = bool(abs(mean[0] - mean[1]) < 6 and abs(mean[1] - mean[2]) < 6)
    return {'w': ti['w'], 'h': ti['h'],
            'mean': [round(float(x), 1) for x in mean],
            'sd': [round(float(x), 1) for x in sd],
            'flat': bool(sd.max() < 1.0), 'gray': gray}


NORMAL_SLOT = 3404557526  # decoded content is a constant flat normal (128,128,255)


def build_material_table(repo, names, tex_table):
    mats = {}
    for pname in repo.package_names():
        pkg = repo.load_package(pname, load_blobs=True)
        for e in pkg.entries:
            if type_name(e.type_id) != 'material':
                continue
            try:
                r = get_codec(e.type_id).decode(e, names, None)
            except Exception:
                continue
            slots = [{'slot': int(t['unknown']), 'tex': int(t['id'])}
                     for t in r.ir.get('textures') or []]
            cand = [(tex_table[s['tex']]['w'] * tex_table[s['tex']]['h'], s['tex'])
                    for s in slots if s['tex'] in tex_table]
            normal = [s2['tex'] for s2 in slots
                      if s2['slot'] == NORMAL_SLOT and s2['tex'] in tex_table]
            mats[e.file_id] = {'albedo': max(cand)[1] if cand else None,
                               'normal': normal[0] if normal else None,
                               'slots': slots,
                               'template': r.ir.get('parent_material_template')}
    return mats


def build_bone_names(repo, names):
    out = {}
    for pname in repo.package_names():
        pkg = repo.load_package(pname, load_blobs=True)
        for e in pkg.entries:
            if type_name(e.type_id) != 'bones':
                continue
            try:
                r = get_codec(e.type_id).decode(e, names, None)
            except Exception:
                continue
            for b in r.ir.get('bones') or []:
                if b.get('name'):
                    out[str(b.get('hash'))] = b['name']
    return out


def skeleton_of(rec):
    """Local transform graph -> (parent list, world bind matrices in glTF axes)."""
    trs = rec['transforms']
    n = len(trs)
    parent = []
    for i, t in enumerate(trs):
        pb = t.get('parent_bone')
        if pb is None or not (0 <= pb < n) or pb == i:
            parent.append(None)
        else:
            parent.append(pb)
    # a parent link that closes a loop (or repeats itself) is demoted to a root,
    # so the emitted node tree and the bind matrices always describe the same graph
    realparent = []
    for i in range(n):
        chain, cur, ok = {i}, parent[i], True
        while cur is not None:
            if cur in chain:
                ok = False
                break
            chain.add(cur)
            cur = parent[cur]
        realparent.append(parent[i] if ok else None)
    glob = [None] * n

    def resolve(i):
        if glob[i] is not None:
            return glob[i]
        M = CINV @ _mat4(trs[i]['matrix']) @ C
        p = realparent[i]
        glob[i] = M if p is None else M @ resolve(p)
        return glob[i]

    roots = []
    sys.setrecursionlimit(10000)
    loc = [CINV @ _mat4(t['matrix']) @ C for t in trs]
    for i in range(n):
        resolve(i)
        if realparent[i] is None:
            roots.append(i)
    return realparent, glob, loc, roots


def export(data_dir, out_path, ext_texture_dir=None):
    repo = Repository.open(data_dir)
    names = NameTable()
    g = Glb()

    tex_table = build_texture_table(repo, names)
    mat_table = build_material_table(repo, names, tex_table)
    bone_names = build_bone_names(repo, names)
    print('textures %d  materials %d  bone names %d' % (len(tex_table), len(mat_table), len(bone_names)))

    slot_report = {}
    if ext_texture_dir:
        os.makedirs(os.path.join(ext_texture_dir, 'images'), exist_ok=True)
        for fid, ti in tex_table.items():
            with open(os.path.join(ext_texture_dir, 'images', format(fid, '016X') + '.png'), 'wb') as f:
                f.write(ti['png'])
        slots = {}
        for m in mat_table.values():
            for s in m['slots']:
                slots.setdefault(s['slot'], set()).add(s['tex'])
        for slot, tex_ids in sorted(slots.items()):
            entries = []
            for tid in sorted(tex_ids):
                ti = tex_table.get(tid)
                if not ti:
                    entries.append({'texture': format(tid, '016X'), 'missing': True})
                    continue
                entries.append({'texture': format(tid, '016X'), **classify_slot(ti)})
                with open(os.path.join(ext_texture_dir, 'slot_%d_%s.png' % (slot, format(tid, '016X'))), 'wb') as f:
                    f.write(ti['png'])
            slot_report[str(slot)] = entries

    records = []
    for pname in repo.package_names():
        pkg = repo.load_package(pname, load_blobs=True)
        for e in pkg.entries:
            if type_name(e.type_id) != 'mesh':
                continue
            ir = get_codec(e.type_id).decode(e, names, None).ir
            lods = [m.get('lod_index', 0) for m in ir['meshes']]
            if not lods:
                continue
            records.append({'file_id': e.file_id, 'ir': ir, 'gpu': bytes(e.gpu_data or b''),
                            'transforms': ir.get('transforms') or [], 'target_lod': min(lods)})

    sampler = g.add_sampler(10497)
    tex_index = {}
    mat_index = {}
    report = []

    for rec in records:
        ir, gpu = rec['ir'], rec['gpu']
        version = ir.get('version')
        parent, glob, loc, roots = skeleton_of(rec)

        joint_node = {}
        for i, t in enumerate(rec['transforms']):
            h = str(t.get('name_hash'))
            joint_node[i] = len(g.nodes)
            g.nodes.append({'name': bone_names.get(h) or t.get('name') or ('bone_' + h),
                            'matrix': [float(x) for x in loc[i].flatten('C')]})
        for i in range(len(rec['transforms'])):
            if parent[i] is not None and parent[i] in joint_node:
                g.nodes[joint_node[parent[i]]].setdefault('children', []).append(joint_node[i])
        for r in roots:
            g.roots.append(joint_node[r])

        ibm = []
        for i in range(len(rec['transforms'])):
            ibm.extend([float(x) for x in np.linalg.inv(glob[i]).flatten('C')])
        iv = g.add_view(b''.join(struct.pack('<f', x) for x in ibm))
        ia = g.add_acc(iv, 5126, len(rec['transforms']), 'MAT4')
        skin_id = len(g.skins)
        g.skins.append({'name': 'skin_%s' % format(rec['file_id'], '016X'),
                        'joints': [joint_node[i] for i in range(len(rec['transforms']))],
                        'inverseBindMatrices': ia})

        slot_to_material = {}
        for mm in ir.get('materials') or []:
            sid, mid = mm.get('slot_id'), mm.get('material_id')
            if sid is not None and mid:
                slot_to_material[sid] = int(mid)

        vcache = {}
        entry_prims = []
        entry_bbox = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]
        for m in ir['meshes']:
            if m.get('lod_index', 0) != rec['target_lod']:
                continue
            si = m.get('stream_index', 0)
            if si >= len(ir['streams']):
                continue
            st = ir['streams'][si]
            if si not in vcache:
                vcache[si] = decode_stream_vertices(gpu, st, version)
            verts = vcache[si]
            slot_ids = m.get('material_slot_ids') or []
            for sec in m.get('sections') or []:
                voff, nv = sec['vertex_offset'], sec['num_vertices']
                ioff, ni = sec['index_offset'], sec['num_indices']
                if nv == 0 or ni == 0:
                    continue
                sub = verts[voff:voff + nv]
                if not sub or len(sub) < 3:
                    continue
                pos, nrm, uvs, jts, wts = [], [], [], [], []
                for v in sub:
                    p = v.get('position') or [0.0, 0.0, 0.0]
                    n = v.get('normal') or [0.0, 0.0, 1.0]
                    t = v.get('uv0') or [0.0, 0.0]
                    pos.append([p[0], p[2], -p[1]])
                    nrm.append([n[0], n[2], -n[1]])
                    uvs.append([t[0], 1.0 - t[1]])
                    bi = v.get('bone_index0') or [0, 0, 0, 0]
                    bw = v.get('bone_weight0')
                    if bw is None:
                        w = [0.0, 0.0, 0.0, 0.0]
                    elif isinstance(bw, (list, tuple)):
                        w = [float(x) for x in bw]
                    else:
                        w = [float(bw), 0.0, 0.0, 0.0]
                    w = (w + [0.0, 0.0, 0.0, 0.0])[:4]
                    bi = (list(bi) + [0, 0, 0, 0])[:4]
                    s = sum(w)
                    if s > 1e-6:
                        w = [x / s for x in w]
                        jl = [b if 0 <= b < len(glob) else 0 for b in bi]
                    else:
                        w, jl = [1.0, 0.0, 0.0, 0.0], [0, 0, 0, 0]
                    jts.append(jl)
                    wts.append(w)
                ib = st['index_buffer']
                isz = ib.get('index_size', 2) or 2
                ibase = ib['offset'] + ioff * isz
                idx = []
                for k in range(ni):
                    o = ibase + k * isz
                    if o + isz > len(gpu):
                        break
                    idx.append(int.from_bytes(gpu[o:o + isz], 'little'))
                if not idx:
                    continue
                mn = min(idx)
                shift = voff if mn >= voff else 0
                idx = [i - shift for i in idx]
                n_v = len(pos)
                idx = [i if 0 <= i < n_v else 0 for i in idx]

                mat_idx = 0
                if slot_ids:
                    slot = sec.get('material_slot_id')
                    if slot is None:
                        slot = slot_ids[min(sec.get('material_index', 0), len(slot_ids) - 1)]
                    key = slot_to_material.get(slot, slot)
                    if key not in mat_index:
                        mat_index[key] = len(g.materials)
                        pbr = {'baseColorFactor': [1.0, 1.0, 1.0, 1.0],
                               'metallicFactor': 0.0, 'roughnessFactor': 0.8}
                        mi = mat_table.get(key)
                        albedo = mi['albedo'] if mi else None
                        if albedo and albedo in tex_table:
                            if albedo not in tex_index:
                                tex_index[albedo] = g.add_image_png(
                                    tex_table[albedo]['png'], 'tex_' + format(albedo, '016X'), sampler)
                            pbr['baseColorTexture'] = {'index': tex_index[albedo]}
                        mdict = {'name': 'mat_' + format(key, '016X'),
                                 'pbrMetallicRoughness': pbr, 'doubleSided': True}
                        nrm_id = (mat_table.get(key) or {}).get('normal')
                        if nrm_id and nrm_id in tex_table:
                            if nrm_id not in tex_index:
                                tex_index[nrm_id] = g.add_image_png(
                                    tex_table[nrm_id]['png'], 'nrm_' + format(nrm_id, '016X'), sampler)
                            mdict['normalTexture'] = {'index': tex_index[nrm_id]}
                        g.materials.append(mdict)
                    mat_idx = mat_index[key]

                pv = g.add_view(b''.join(struct.pack('<3f', *p) for p in pos), 34962)
                nv_ = g.add_view(b''.join(struct.pack('<3f', *_norm(n)) for n in nrm), 34962)
                uv_ = g.add_view(b''.join(struct.pack('<2f', *t) for t in uvs), 34962)
                jv_ = g.add_view(b''.join(struct.pack('<4H', *j) for j in jts), 34962)
                wv_ = g.add_view(b''.join(struct.pack('<4f', *w) for w in wts), 34962)
                mins = [min(p[i] for p in pos) for i in range(3)]
                maxs = [max(p[i] for p in pos) for i in range(3)]
                for i in range(3):
                    entry_bbox[i] = min(entry_bbox[i], mins[i])
                    entry_bbox[3 + i] = max(entry_bbox[3 + i], maxs[i])
                attrs = {
                    'POSITION': g.add_acc(pv, 5126, len(pos), 'VEC3', mins, maxs),
                    'NORMAL': g.add_acc(nv_, 5126, len(nrm), 'VEC3'),
                    'TEXCOORD_0': g.add_acc(uv_, 5126, len(uvs), 'VEC2'),
                    'JOINTS_0': g.add_acc(jv_, 5123, len(jts), 'VEC4'),
                    'WEIGHTS_0': g.add_acc(wv_, 5126, len(wts), 'VEC4'),
                }
                if n_v > 65535:
                    idata = b''.join(struct.pack('<I', i) for i in idx)
                    ct = 5125
                else:
                    idata = b''.join(struct.pack('<H', i) for i in idx)
                    ct = 5123
                ivw = g.add_view(idata, 34963)
                entry_prims.append({'attributes': attrs,
                                    'indices': g.add_acc(ivw, ct, len(idx), 'SCALAR'),
                                    'mode': 4, 'material': mat_idx})
        if not entry_prims:
            continue
        mname = 'mesh_%s_lod%d' % (format(rec['file_id'], '016X'), rec['target_lod'])
        g.meshes.append({'name': mname, 'primitives': entry_prims})
        g.nodes.append({'name': mname, 'mesh': len(g.meshes) - 1, 'skin': skin_id})
        g.roots.append(len(g.nodes) - 1)
        report.append((mname, len(entry_prims), len(rec['transforms']),
                       [round(x, 3) for x in entry_bbox]))

    data = g.to_bytes(os.path.splitext(os.path.basename(out_path))[0])
    with open(out_path, 'wb') as f:
        f.write(data)
    meta = {'joints_total': sum(r[2] for r in report),
            'nodes': len(g.nodes), 'skins': len(g.skins),
            'slot_report': slot_report}
    return report, len(g.materials), len(g.images), os.path.getsize(out_path), meta


if __name__ == '__main__':
    data_dir, out = sys.argv[1], sys.argv[2]
    ext = sys.argv[3] if len(sys.argv) > 3 else None
    rep, nmats, nimg, size, meta = export(data_dir, out, ext_texture_dir=ext)
    print('meshes %d  materials %d  images %d  size %d' % (len(rep), nmats, nimg, size))
    print('joints %d  nodes %d  skins %d' % (meta['joints_total'], meta['nodes'], meta['skins']))
    for r in rep:
        print('  ', r)
