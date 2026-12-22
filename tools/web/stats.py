"""打印站点统计，供 workflow summary 使用。"""
import json, sys


def main():
    mf = json.load(open(sys.argv[1], encoding='utf-8'))
    tx = json.load(open(sys.argv[2], encoding='utf-8')) if len(sys.argv) > 2 else {}
    c = mf['counts']
    paired = sum(1 for m in mf['meshes'] if m['anims'])
    print('meshes=%d anims=%d fails=%d groups=%d' % (c['meshes'], c['anims'], c['fails'], c['groups']))
    print('meshes_with_anim=%d/%d' % (paired, len(mf['meshes'])))
    if tx:
        print('textures=%d materials=%d low_conf=%d'
              % (tx.get('texture_count', 0), tx.get('material_count', 0), tx.get('low_confidence', 0)))
    print('')
    print('| 骨骼组 | 骨骼数 | 模型 | 动画 |')
    print('| --- | --- | --- | --- |')
    for g in mf['groups'][:20]:
        print('| %s | %d | %d | %d |' % (g['sig'], g['bones'], len(g['meshes']), len(g['anims'])))
    pc = mf.get('counts') or {}
    if 'path_missing' in pc:
        print('path check: ok=%s fixed=%s missing=%s'
              % (pc.get('path_ok'), pc.get('path_fixed'), pc.get('path_missing')))
    if mf.get('fails'):
        print('')
        print('失败样例（共 %d）：' % len(mf['fails']))
        for f in mf['fails'][:10]:
            if isinstance(f, dict):
                print('- %s — %s' % (f.get('src') or f.get('file') or '?', f.get('error') or '?'))
            else:
                print('- %s' % f)


if __name__ == '__main__':
    main()
