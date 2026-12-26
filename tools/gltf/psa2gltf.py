"""PSA -> glTF 动画（零依赖），输出 animation-only GLB。

PSA 布局:
  BONENAMES: 120 B/骨骼  name[64] pad[4] nchild[4] parent[4] quat[16] pos[12] len[12] pad[4]
  ANIMINFO : 168 B/条    Name[64] Group[64] TotalBones@128 RootInclude@132 KCStyle@136
                         KeyQuotum@140 KeyReduction@144(f) TrackTime@148(f) AnimRate@152(f)
                         StartBone@156 FirstRawFrame@160 NumRawFrames@164
  ANIMKEYS : 32 B/键     pos[12] quat[16] time[4]
"""
import struct, json, os, math


def read_chunks(data):
    """VChunkHeader = name[20] + typeflag[4] + dataSize[4] + dataCount[4] = 32B"""
    out = []
    off = 0
    while off + 32 <= len(data):
        name = data[off:off+20].split(b'\x00')[0].decode('latin1', 'ignore')
        dsize, dcount = struct.unpack_from('<ii', data, off+24)
        off += 32
        out.append((name, dsize, dcount, off))
        if name == 'ANIMKEYS':
            break
        if dsize > 0 and dcount > 0:
            off += dsize*dcount
        elif dsize > 0:
            break
    return out


def parse_psa(path):
    data = open(path, 'rb').read()
    ch = {nm: (sz, cnt, st) for nm, sz, cnt, st in read_chunks(data)}
    bones = []
    if 'BONENAMES' in ch:
        sz, cnt, st = ch['BONENAMES']
        for i in range(cnt):
            o = st + i*sz
            name = data[o:o+64].split(b'\x00')[0].decode('latin1', 'ignore')
            nchild = struct.unpack_from('<i', data, o+68)[0] if sz >= 72 else 0
            parent = struct.unpack_from('<i', data, o+72)[0] if sz >= 76 else -1
            bones.append(dict(name=name, parent=parent, nchild=nchild))
    info = {}
    if 'ANIMINFO' in ch:
        sz, cnt, st = ch['ANIMINFO']
        o = st
        info['name'] = data[o:o+64].split(b'\x00')[0].decode('latin1', 'ignore')
        info['group'] = data[o+64:o+128].split(b'\x00')[0].decode('latin1', 'ignore')
        info['total_bones'] = struct.unpack_from('<i', data, o+128)[0]
        info['key_quotum'] = struct.unpack_from('<i', data, o+140)[0]
        info['track_time'] = struct.unpack_from('<f', data, o+148)[0]
        info['rate'] = struct.unpack_from('<f', data, o+152)[0]
        info['start_bone'] = struct.unpack_from('<i', data, o+156)[0]
        info['num_frames'] = struct.unpack_from('<i', data, o+164)[0]

    keys = []  # (bone_idx, frame_idx, pos, quat, time)
    if 'ANIMKEYS' in ch:
        sz, cnt, st = ch['ANIMKEYS']
        nb = info.get('total_bones') or len(bones) or 1
        bad = 0
        for i in range(cnt):
            o = st + i*sz
            try:
                px, py, pz = struct.unpack_from('<3f', data, o)
                qx, qy, qz, qw = struct.unpack_from('<4f', data, o+12)
                t = struct.unpack_from('<f', data, o+28)[0]
            except Exception:
                bad += 1
                continue
            bi = i % nb
            fi = i // nb
            keys.append((bi, fi, (px, py, pz), (qx, qy, qz, qw), t))
        if bad:
            print('[psa] %s skip-malformed-keys=%d' % (path, bad))
    if not bones and keys:
        # PSA 未带 BONENAMES：按 key 里的骨骼索引补占位骨骼，保证通道可落地
        mx = max(k[0] for k in keys) + 1
        bones = [dict(name='bone_%d' % i, parent=(i-1 if i else -1), nchild=0) for i in range(mx)]
        print('[psa] %s synthetic-bones=%d' % (path, mx))
    return dict(bones=bones, info=info, keys=keys, nkeys=ch.get('ANIMKEYS', (0, 0, 0))[1])


def build_anim_glb(psa, joint_filter=None, name='anim'):
    bones = psa['bones']
    info = psa['info']
    keys = psa['keys']
    nb = len(bones)

    # 按骨骼聚合
    per_bone = [[] for _ in range(nb)]
    for bi, fi, pos, quat, t in keys:
        if 0 <= bi < nb:
            L = math.sqrt(sum(v*v for v in quat))
            if L < 1e-6:
                continue
            per_bone[bi].append((fi, t, pos, quat))

    nodes = [{'name': b['name'] or ('bone_%d' % i)} for i, b in enumerate(bones)]
    for i, b in enumerate(bones):
        p = b['parent']
        if 0 <= p < nb and p != i:
            nodes[p].setdefault('children', []).append(i)
    roots = [i for i, b in enumerate(bones) if not (0 <= b['parent'] < nb and b['parent'] != i)]

    bin_ = bytearray()
    views = []
    accessors = []

    def add_view(data, target=None):
        while len(bin_) % 4:
            bin_.append(0)
        off = len(bin_)
        bin_.extend(data)
        v = {'buffer': 0, 'byteOffset': off, 'byteLength': len(data)}
        if target:
            v['target'] = target
        views.append(v)
        return len(views)-1

    def add_acc(view, ctype, count, atype, mn=None, mx=None):
        a = {'bufferView': view, 'componentType': ctype, 'count': count, 'type': atype}
        if mn is not None:
            a['min'] = mn
            a['max'] = mx
        accessors.append(a)
        return len(accessors)-1

    samplers = []
    channels = []
    for bi in range(nb):
        frames = per_bone[bi]
        if len(frames) < 2:
            continue
        frames.sort(key=lambda x: x[0])
        times = [f[1] for f in frames]
        # 时间轴一律以「帧序号 / AnimRate」为准：ActorX PSA 的 KeyTime 字段在
        # 本项目中恒为常量（全 1.0），直接采信会让整段动画塌缩到同一时刻，
        # 播放器表现为动作与模型完全脱离。仅在 KeyTime 与帧序号推导时长吻合时保留。
        rate = info.get('rate') or 30.0
        try:
            rate = float(rate)
        except Exception:
            rate = 30.0
        if not (rate > 0):
            rate = 30.0
        ideal = (len(frames) - 1) / rate if len(frames) > 1 else 0.0
        mono = len(times) > 1 and all(times[i] < times[i + 1] for i in range(len(times) - 1))
        uniq = len(set(round(t, 6) for t in times))
        bad_time = (not mono) or uniq <= 1 or max(times) <= 1e-6
        if not bad_time and ideal > 1e-6:
            bad_time = abs(max(times) - ideal) > 0.25 * ideal
        if bad_time:
            times = [f[0] / rate for f in frames]

        tv = add_view(struct.pack('<%df' % len(times), *times))
        t_acc = add_acc(tv, 5126, len(times), 'SCALAR', [min(times)], [max(times)])

        # 旋转
        quats = []
        prev = None
        for f in frames:
            q = f[3]
            L = math.sqrt(sum(v*v for v in q)) or 1.0
            q = tuple(v/L for v in q)
            if prev is not None:
                dot = sum(a*b for a, b in zip(q, prev))
                if dot < 0:
                    q = tuple(-v for v in q)
            prev = q
            quats.append(q)
        qv = add_view(struct.pack('<%df' % (len(quats)*4), *[c for q in quats for c in q]))
        q_acc = add_acc(qv, 5126, len(quats), 'VEC4')
        samplers.append({'input': t_acc, 'output': q_acc, 'interpolation': 'LINEAR'})
        channels.append({'sampler': len(samplers)-1, 'target': {'node': bi, 'path': 'rotation'}})

        # 位移
        poss = [f[2] for f in frames]
        pv = add_view(struct.pack('<%df' % (len(poss)*3), *[c for p in poss for c in p]))
        p_acc = add_acc(pv, 5126, len(poss), 'VEC3')
        samplers.append({'input': t_acc, 'output': p_acc, 'interpolation': 'LINEAR'})
        channels.append({'sampler': len(samplers)-1, 'target': {'node': bi, 'path': 'translation'}})

    while len(bin_) % 4:
        bin_.append(0)

    anim_name = info.get('name') or name
    gltf = {
        'asset': {'version': '2.0', 'generator': 'marvis-psa2gltf'},
        'scene': 0,
        'scenes': [{'nodes': roots}],
        'nodes': nodes,
        'animations': [{'name': anim_name, 'channels': channels, 'samplers': samplers}],
        'buffers': [{'byteLength': len(bin_)}],
        'bufferViews': views,
        'accessors': accessors,
    }
    js = json.dumps(gltf, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    while len(js) % 4:
        js += b' '
    bc = bytes(bin_)
    total = 12 + 8 + len(js) + 8 + len(bc)
    out = bytearray()
    out += struct.pack('<III', 0x46546C67, 2, total)
    out += struct.pack('<II', len(js), 0x4E4F534A) + js
    out += struct.pack('<II', len(bc), 0x004E4942) + bc
    return bytes(out), dict(name=anim_name, bones=nb, frames=info.get('num_frames'),
                            rate=info.get('rate'), channels=len(channels))


if __name__ == '__main__':
    import sys
    src, dst = sys.argv[1], sys.argv[2]
    p = parse_psa(src)
    glb, st = build_anim_glb(p, name=os.path.splitext(os.path.basename(src))[0])
    open(dst, 'wb').write(glb)
    print(dst, len(glb), st)
