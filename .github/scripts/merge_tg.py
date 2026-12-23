import sys, tarfile, shutil, os
d = sys.argv[1]
out = sys.argv[2]
os.makedirs(out, exist_ok=True)

def first_member(tgz, dst):
    with tarfile.open(tgz, 'r:gz') as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            with t.extractfile(m) as f, open(dst, 'wb') as o:
                shutil.copyfileobj(f, o, 4 << 20)
            return m.size, m.name
    return 0, None

for i, name in enumerate(['CV.001.tgz', 'CV.002.tgz']):
    sz, nm = first_member(os.path.join(d, name), os.path.join(out, f'emi.{i+1:03d}'))
    print('part', name, '->', sz, repr(nm), flush=True)

shutil.copyfile(os.path.join(d, 'CV.003.tgz'), os.path.join(out, 'emi.003'))
final = os.path.join(out, 'EMI.7z')
with open(final, 'wb') as o:
    for p in ['emi.001', 'emi.002', 'emi.003']:
        fp = os.path.join(out, p)
        print('append', p, os.path.getsize(fp), flush=True)
        with open(fp, 'rb') as f:
            shutil.copyfileobj(f, o, 8 << 20)
        os.remove(fp)
print('FINAL', final, os.path.getsize(final), flush=True)
