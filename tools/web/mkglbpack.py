#!/usr/bin/env python3
"""把 site/glb 下的全部 GLB 顺序拼成一个二进制容器，并输出索引 packs.json。

容器格式：所有文件的原始字节顺序拼接，无任何头部；定位完全依赖 packs.json 中的 off/len。
站点前端通过 HTTP Range 请求从快源（gh-proxy / github.fxxk.dedyn.io / gh.jsdelivr.fyi）
只取某个 GLB 的字节段，再用 GLTFLoader.parse 解析，从而绕开 github.io 直连极慢的问题。

用法：
  python3 tools/web/mkglbpack.py --glb-dir site/glb --manifest site/manifest.json \
    --bin usmap-glb.bin --out site/packs.json \
    --asset-url https://github.com/OWNER/REPO/releases/download/usmap-glb/usmap-glb.bin
"""
import argparse
import json
import os
import sys

DEFAULT_SOURCES = ",".join([
    "https://gh-proxy.com/",
    "https://github.fxxk.dedyn.io/",
    "https://gh.jsdelivr.fyi/",
])


def norm(rel):
    s = str(rel or "").replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.lstrip("/")


def collect(manifest, glb_dir):
    """按 manifest 顺序收集 out 路径，再补上磁盘上有但 manifest 未列的 GLB。"""
    names, seen = [], set()

    def push(p):
        p = norm(p)
        if not p or p in seen:
            return
        if not p.lower().endswith(".glb"):
            return
        seen.add(p)
        names.append(p)

    for row in list(manifest.get("meshes") or []) + list(manifest.get("anims") or []):
        push(row.get("out"))

    extra = []
    for root, _dirs, files in os.walk(glb_dir):
        for f in files:
            if f.lower().endswith(".glb"):
                rel = norm(os.path.relpath(os.path.join(root, f), glb_dir))
                if rel not in seen:
                    extra.append(rel)
    for rel in sorted(extra):
        push(rel)

    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb-dir", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--bin", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--asset-url", required=True)
    ap.add_argument("--sources", default=DEFAULT_SOURCES)
    ap.add_argument("--max-bytes", type=int, default=1900 * 1024 * 1024,
                    help="容器体积上限，超出直接失败（GitHub Release 单文件上限 2GB）")
    a = ap.parse_args()

    with open(a.manifest, encoding="utf-8") as fp:
        mf = json.load(fp)

    names = collect(mf, a.glb_dir)
    if not names:
        sys.exit("未在 %s 下找到任何 GLB" % a.glb_dir)

    missing = [n for n in names if not os.path.isfile(os.path.join(a.glb_dir, n))]
    if missing:
        print("缺失 %d 个 GLB，前 5 个：" % len(missing))
        for m in missing[:5]:
            print("  " + m)
        sys.exit("manifest 声明的 GLB 未能落盘，先修复 source 再打包")

    total = 0
    files = {}
    with open(a.bin, "wb") as w:
        for rel in names:
            p = os.path.join(a.glb_dir, rel)
            size = os.path.getsize(p)
            files[rel] = {"off": total, "len": size}
            with open(p, "rb") as r:
                while True:
                    buf = r.read(1 << 20)
                    if not buf:
                        break
                    w.write(buf)
            total += size
            if total > a.max_bytes:
                sys.exit("容器已达 %d 字节，超过上限 %d" % (total, a.max_bytes))

    pack = {
        "v": 1,
        "asset": a.asset_url,
        "size": total,
        "count": len(files),
        "sources": [s.strip() for s in a.sources.split(",") if s.strip()],
        "files": files,
    }
    with open(a.out, "w", encoding="utf-8") as fp:
        json.dump(pack, fp, ensure_ascii=False, separators=(",", ":"))

    biggest = max(files.items(), key=lambda kv: kv[1]["len"])
    print("container=%s bytes=%d files=%d packs=%s"
          % (a.bin, total, len(files), a.out))
    print("largest=%s (%d bytes)" % (biggest[0], biggest[1]["len"]))


if __name__ == "__main__":
    main()
