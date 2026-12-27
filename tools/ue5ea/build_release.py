#!/usr/bin/env python3
"""UE5EA 七模型带贴图 GLB 构建（CI 版，零本地路径依赖）。

基线：从 GitHub Release 拉取 base-tag 的 7 个 GLB / viewer.html / slot-mapping.csv / 预览 zip，
重绘 LAPIN 9 个贴图槽并重建 LAPIN.glb，其余 6 模型沿用基线字节，产出 dist/ 全套交付物并自校验。

用法：
  python build_release.py --base-tag ue5ea-models-all7-textured-v7-20261227 \
      --out-tag ue5ea-models-all7-textured-v8-20261227 --date 2026-12-27 --out-dir dist
离线（本地已放好基线目录，命名 <NAME>.glb 等）：
  python build_release.py --offline-base /path/glb_v7 --base-tag ... --out-tag ... --date ...
"""
import argparse, hashlib, json, os, shutil, struct, sys, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ["HARUNA", "MOMO", "YUI", "MIKAN", "YAMI", "TIA", "LAPIN"]
UA = {"User-Agent": "ue5ea-ci-builder"}


def log(*a):
    print(*a, flush=True)


def dl(url, dst, token=None):
    h = dict(UA)
    if token:
        h["Authorization"] = "Bearer " + token
        h["Accept"] = "application/octet-stream"
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f)
    return os.path.getsize(dst)


def gh_json(url, token):
    h = dict(UA)
    h["Authorization"] = "Bearer " + token
    h["Accept"] = "application/vnd.github+json"
    return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=h)))


def fetch_base(repo, tag, workdir, token):
    base = os.path.join(workdir, "base")
    os.makedirs(base, exist_ok=True)
    rel = gh_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", token)
    assets = {a["name"]: a for a in rel.get("assets", [])}
    want = [f"{n}.glb" for n in NAMES] + ["viewer.html", "slot-mapping.csv"]
    prev = [k for k in assets if "previews" in k and k.endswith(".zip")]
    want += prev[:1]
    for name in want:
        if name not in assets:
            if name in prev:
                continue
            raise SystemExit(f"基线资产缺失: {name} (tag={tag})")
        p = os.path.join(base, name)
        dl(assets[name]["browser_download_url"], p, token)
        log(f"base {name} {os.path.getsize(p)}")
    return base, (os.path.join(base, prev[0]) if prev else None)


# ---------- GLB 结构校验 ----------
def glb_struct(path):
    b = open(path, "rb").read()
    magic, ver, total = struct.unpack_from("<4sII", b, 0)
    assert magic == b"glTF" and ver == 2 and total == len(b), f"GLB 头非法: {path}"
    off, js = 12, None
    while off < len(b):
        ln, ty = struct.unpack_from("<II", b, off)
        chunk = b[off + 8: off + 8 + ln]
        if ty == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8").rstrip("\x00 "))
        off += 8 + ln + ((-ln) % 4 if False else 0)
    assert js is not None, f"缺 JSON chunk: {path}"
    pos = [a for a in js.get("accessors", []) if a.get("type") == "VEC3" and a.get("componentType") == 5126]
    verts = max((a["count"] for a in pos), default=0)
    tris = 0
    for m in js.get("meshes", []):
        for p in m.get("primitives", []):
            if "indices" in p:
                tris += js["accessors"][p["indices"]]["count"] // 3
    prims = sum(len(m.get("primitives", [])) for m in js.get("meshes", []))
    imgs = js.get("images", [])
    uniq = set()
    for im in imgs:
        bv = im.get("bufferView")
        uniq.add(js["bufferViews"][bv]["byteLength"] if bv is not None else im.get("uri"))
    return {"bytes": len(b),
            "sha256": hashlib.sha256(b).hexdigest(),
            "verts": verts, "prims": prims, "tris": tris,
            "images": len(imgs), "uniq_images": len(uniq),
            "geofingerprint": hashlib.sha256(
                json.dumps([[a["count"], a.get("min"), a.get("max")] for a in pos]).encode()).hexdigest()[:16]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "ytpdre/usmap-dump"))
    ap.add_argument("--base-tag", required=True)
    ap.add_argument("--out-tag", required=True)
    ap.add_argument("--date", default=None, help="manifest 内日期，固定值可复现字节")
    ap.add_argument("--out-dir", default="dist")
    ap.add_argument("--workdir", default=None)
    ap.add_argument("--offline-base", default=None)
    ap.add_argument("--skip-previews", action="store_true")
    a = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    work = a.workdir or os.path.join(os.getcwd(), ".ue5ea")
    os.makedirs(work, exist_ok=True)
    out = os.path.abspath(a.out_dir)
    prev_dir = os.path.join(out, "previews")
    os.makedirs(prev_dir, exist_ok=True)
    date = a.date or "auto"

    # 1) 基线
    if a.offline_base:
        base, prevzip = os.path.abspath(a.offline_base), None
        log(f"offline base {base}")
    else:
        if not token:
            raise SystemExit("缺少 GITHUB_TOKEN")
        base, prevzip = fetch_base(a.repo, a.base_tag, work, token)

    # 2) 其余 6 模型沿用基线
    for n in NAMES:
        if n != "LAPIN":
            shutil.copyfile(os.path.join(base, f"{n}.glb"), os.path.join(out, f"{n}.glb"))

    # 3) LAPIN 贴图重建
    texdir = os.path.join(work, "lapin_tex_new")
    lapin_out = os.path.join(out, "LAPIN.glb")
    env = dict(os.environ, UE5EA_ROOT=work, UE5EA_TEXDIR=texdir)
    import subprocess
    cmd = [sys.executable, os.path.join(HERE, "lapin_tex_rebuild.py"),
           os.path.join(base, "LAPIN.glb"), lapin_out]
    log("run", " ".join(cmd))
    subprocess.run(cmd, check=True, env=env)

    # 4) 关键校验：几何不变 + 贴图唯一数提升
    bl = glb_struct(os.path.join(base, "LAPIN.glb"))
    nl = glb_struct(lapin_out)
    checks = {
        "lapin_verts_equal": bl["verts"] == nl["verts"],
        "lapin_prims_equal": bl["prims"] == nl["prims"],
        "lapin_tris_equal": bl["tris"] == nl["tris"],
        "lapin_geofingerprint_equal": bl["geofingerprint"] == nl["geofingerprint"],
        "lapin_images_equal": bl["images"] == nl["images"],
        "lapin_uniq_images_up": nl["uniq_images"] > bl["uniq_images"],
    }
    log("checks", json.dumps(checks))
    if not all(checks.values()):
        raise SystemExit("LAPIN 校验失败: " + json.dumps(checks))
    for n in NAMES:
        glb_struct(os.path.join(out, f"{n}.glb"))
    log("所有 GLB 结构合法")

    info = {}
    for n in NAMES:
        s = glb_struct(os.path.join(out, f"{n}.glb"))
        info[n] = {"size": s["bytes"], "sha256": s["sha256"]}
        log(f"{n} {s['bytes']} {s['sha256'][:12]}")

    # 5) 预览
    if not a.skip_previews:
        if prevzip and os.path.isfile(prevzip):
            with zipfile.ZipFile(prevzip) as z:
                for m in z.namelist():
                    bn = os.path.basename(m)
                    if bn.lower().endswith(".png") and not bn.startswith("LAPIN"):
                        with z.open(m) as f, open(os.path.join(prev_dir, bn), "wb") as g:
                            shutil.copyfileobj(f, g)
                        log("preview from base", bn)
        src = open(os.path.join(HERE, "raster.py")).read()
        src = src.split('def sheet(')[0] \
            .replace("W, SRC_A, SRC_B, OUT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]",
                     "W=SRC_A=SRC_B=OUT=None") \
            .replace("os.makedirs(OUT, exist_ok=True)", "")
        g = {"__file__": os.path.join(HERE, "raster.py"), "__name__": "raster_part"}
        exec(compile(src, "raster_part", "exec"), g)
        tris, bbox, facing = g["collect"](lapin_out)
        for v in ("front", "back", "side"):
            im = g["draw_view"](tris, bbox, facing, v)
            p = os.path.join(prev_dir, f"LAPIN_{v}.png")
            im.save(p)
            log("preview", os.path.basename(p), im.size, "tris", len(tris))

    # 6) viewer / slot-mapping
    shutil.copyfile(os.path.join(base, "slot-mapping.csv"), os.path.join(out, "slot-mapping.csv"))
    v = open(os.path.join(base, "viewer.html"), encoding="utf-8").read()
    v = v.replace(a.base_tag, a.out_tag).replace("v7", "v8") if "-v7-" in a.base_tag else v.replace(a.base_tag, a.out_tag)
    open(os.path.join(out, "viewer.html"), "w", encoding="utf-8").write(v)

    # 7) SHA256SUMS + manifest
    lines = [f"{info[n]['sha256']}  {n}.glb" for n in NAMES]
    lines.append(f"{hashlib.sha256(open(os.path.join(out,'viewer.html'),'rb').read()).hexdigest()}  viewer.html")
    lines.append(f"{hashlib.sha256(open(os.path.join(out,'slot-mapping.csv'),'rb').read()).hexdigest()}  slot-mapping.csv")
    open(os.path.join(out, "SHA256SUMS.txt"), "w").write("\n".join(lines) + "\n")

    man = [f"目录：{a.out_tag}（generated {date}）",
           f"vs 基线 {a.base_tag}：仅 LAPIN 车辆贴图重建（车窗/徽标/轮胎/轮毂/刹车 9 个贴图槽 256→512 并重绘语义），几何与图元完全一致；其余 6 模型与基线字节一致。",
           "",
           "GLB文件（由AI生成，仅供参考）："]
    man += [f"- {n}.glb: {info[n]['size']}" for n in NAMES]
    man += [f"- viewer.html: {os.path.getsize(os.path.join(out,'viewer.html'))}",
            f"- slot-mapping.csv: {os.path.getsize(os.path.join(out,'slot-mapping.csv'))}",
            "",
            "NOTE: material slot order is still a geometry/UV inferred mapping, NOT the original UE import order.",
            "NOTE: LAPIN 贴图为按材质语义重绘的 512 贴图，非原始 UE 源贴图；几何哈希与基线一致。",
            "NOTE: preview PNG are software-rasterized front/back/side; LAPIN_front/back 为本次新渲染。"]
    open(os.path.join(out, "manifest.txt"), "w", encoding="utf-8").write("\n".join(man) + "\n")

    # 8) 打包（固定时间戳与属性，保证同输入可复现字节）
    FIXED = tuple(int(x) for x in a.date.split("-")) + (0, 0, 0)  # 2026-12-27 -> (2026,12,27,0,0,0)

    def add(z, src, arc):
        zi = zipfile.ZipInfo(arc, date_time=FIXED)
        zi.compress_type = zipfile.ZIP_DEFLATED
        zi.external_attr = 0o100644 << 16
        with open(src, "rb") as f:
            z.writestr(zi, f.read())

    bundle = os.path.join(out, f"{a.out_tag}.zip")
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as z:
        for n in NAMES:
            add(z, os.path.join(out, f"{n}.glb"), f"{n}.glb")
        for f in ("viewer.html", "slot-mapping.csv", "SHA256SUMS.txt", "manifest.txt"):
            add(z, os.path.join(out, f), f)
        for f in sorted(os.listdir(prev_dir)):
            add(z, os.path.join(prev_dir, f), f"previews/{f}")
    prevzip_out = os.path.join(out, f"ue5ea-all7-previews-{a.out_tag.replace('ue5ea-models-all7-textured-','')}.zip")
    with zipfile.ZipFile(prevzip_out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(prev_dir)):
            add(z, os.path.join(prev_dir, f), f)

    summary = {"out_tag": a.out_tag, "base_tag": a.base_tag, "models": info,
               "lapin_check": checks,
               "lapin_struct": {k: nl[k] for k in ("verts", "prims", "tris", "images", "uniq_images", "geofingerprint")},
               "bundle": {"name": os.path.basename(bundle),
                          "size": os.path.getsize(bundle),
                          "sha256": hashlib.sha256(open(bundle, "rb").read()).hexdigest()},
               "previews": {"name": os.path.basename(prevzip_out),
                            "size": os.path.getsize(prevzip_out),
                            "sha256": hashlib.sha256(open(prevzip_out, "rb").read()).hexdigest()},
               "files": sorted(os.listdir(out))}
    json.dump(summary, open(os.path.join(out, "summary.json"), "w"), ensure_ascii=False, indent=1)
    log("SUMMARY " + json.dumps(summary["bundle"]))
    log("DONE")


if __name__ == "__main__":
    main()
