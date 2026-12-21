"""Unpack the Akari HD2 Mod bundle into per-variant loose patch data directories.

The published bundle `Akari_HD2Mod_IAS.zip` contains one nested zip per variant
(`Akari-Original.zip`, `Akari-Splash.zip`, `Akari-Transcend.zip`). Each nested zip
holds `manifest.json`, `preview.png` and an `Addon/` directory with the actual
Stingray patch files. srkit expects a loose layout directory shaped like
`<data>/9ba626afa44a3aa3.patch_0`, so this script copies `Addon/*` into
`<work>/<Variant>/data/`.

usage: prepare_data.py <bundle.zip> <workdir>
"""
import json
import os
import sys
import zipfile

VARIANTS = ('Akari-Original', 'Akari-Splash', 'Akari-Transcend')


def main(bundle, workdir):
    os.makedirs(workdir, exist_ok=True)
    with zipfile.ZipFile(bundle) as outer:
        names = outer.namelist()
        summary = {}
        for name in names:
            stem = os.path.splitext(os.path.basename(name))[0]
            if not name.lower().endswith('.zip') or stem not in VARIANTS:
                continue
            vdir = os.path.join(workdir, stem)
            os.makedirs(vdir, exist_ok=True)
            nested = os.path.join(vdir, 'source.zip')
            with open(nested, 'wb') as f:
                f.write(outer.read(name))
            inner = os.path.join(vdir, 'inner')
            with zipfile.ZipFile(nested) as z:
                z.extractall(inner)
            addon = os.path.join(inner, 'Addon')
            if not os.path.isdir(addon):
                raise SystemExit('no Addon/ in %s' % name)
            data = os.path.join(vdir, 'data')
            os.makedirs(data, exist_ok=True)
            files = []
            for f in sorted(os.listdir(addon)):
                src = os.path.join(addon, f)
                if not os.path.isfile(src):
                    continue
                with open(src, 'rb') as r, open(os.path.join(data, f), 'wb') as w:
                    w.write(r.read())
                files.append(f)
            manifest = {}
            mpath = os.path.join(inner, 'manifest.json')
            if os.path.isfile(mpath):
                with open(mpath, 'r', encoding='utf-8') as f:
                    manifest = json.load(f)
            summary[stem] = {
                'data_dir': data,
                'files': files,
                'bytes': sum(os.path.getsize(os.path.join(data, f)) for f in files),
                'name': manifest.get('Name') or stem,
            }
            print('%-16s %d files  %.1f MB  %s' % (
                stem, len(files), summary[stem]['bytes'] / 1048576, summary[stem]['name']))
    if not summary:
        raise SystemExit('no variant zip found inside %s' % bundle)
    with open(os.path.join(workdir, 'prepare.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, indent=2)
    print('wrote', os.path.join(workdir, 'prepare.json'))


if __name__ == '__main__':
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
