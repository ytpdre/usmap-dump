#!/usr/bin/env python3
"""把 dist/ 中变化的模型与元数据同步到 Pages 站点仓库，并切换 release_tag 与 jsDelivr 固定 commit（幂等）。

两步提交：assets commit（GLB/预览/viewer/manifest/slot-mapping/SHA256SUMS）→ config commit
（index.html 与 tlrd.json 引用新 assets commit）。固定 commit 必须指向含新资产的提交。
"""
import argparse, base64, hashlib, json, os, re, sys, urllib.error, urllib.request

UA = {"User-Agent": "ue5ea-ci-pages"}
NAMES = ["HARUNA", "MOMO", "YUI", "MIKAN", "YAMI", "TIA", "LAPIN"]
SITE_FRAGMENT = {"MIKAN"}  # 站点以分片形式存放：整文件与 part 分片一并刷新
PART_SIZE = 12582912  # part1 固定 12MiB，剩余为 part2


def call(url, token, method="GET", data=None):
    h = dict(UA)
    h["Authorization"] = "Bearer " + token
    h["Accept"] = "application/vnd.github+json"
    if data is not None:
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(r) as resp:
        body = resp.read()
    return json.loads(body) if body else {}


def blob_sha(data):
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def get_text(api, path, ref, token):
    for ep in (f"{api}/contents/{path}?ref={ref}",):
        d = call(ep, token)
        return base64.b64decode(d["content"]).decode("utf-8"), d
    raise SystemExit("read fail " + path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-repo", default="ytpdre/tlrd")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--subtitle", default="6 人物 + 1 车辆 · 带贴图 GLB · v8 LAPIN 贴图重建")
    ap.add_argument("--dist", default="dist")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--message", default="")
    ap.add_argument("--token", default=os.environ.get("TLRD_TOKEN", ""))
    a = ap.parse_args()
    tok = a.token or os.environ.get("GITHUB_TOKEN", "")
    if not tok:
        sys.exit("缺少 TLRD_TOKEN")
    api = f"https://api.github.com/repos/{a.site_repo}"
    ref = call(f"{api}/git/ref/heads/{a.branch}", tok)
    head = ref["object"]["sha"]
    tree = call(f"{api}/git/trees/{head}?recursive=1", tok)
    have = {t["path"]: t["sha"] for t in tree["tree"] if t["type"] == "blob"}
    print("head", head[:8], "blobs", len(have), flush=True)

    dist = a.dist
    sha256 = {n: hashlib.sha256(open(os.path.join(dist, f"{n}.glb"), "rb").read()).hexdigest() for n in NAMES}
    size = {n: os.path.getsize(os.path.join(dist, f"{n}.glb")) for n in NAMES}

    # 待提交文件：path -> 本地路径
    # 待提交文件：path -> bytes 或本地路径；分片模型同时刷新整文件与 part 分片与预览
    payload = {}
    for n in NAMES:
        p = os.path.join(dist, f"{n}.glb")
        with open(p, "rb") as f:
            data = f.read()
        payload[f"glb/{n}.glb"] = data
        if n in SITE_FRAGMENT:
            parts = [data[o:o + PART_SIZE] for o in range(0, len(data), PART_SIZE)]
            if len(parts) != 2:
                sys.exit(f"{n}: 分片数 {len(parts)} != 2，前端仅支持 part1+part2")
            for i, b in enumerate(parts, 1):
                payload[f"glb/{n}.part{i}"] = b
        for v in ("front", "back"):
            pp = os.path.join(dist, "previews", f"{n}_{v}.png")
            if os.path.isfile(pp):
                payload[f"previews/{n}_{v}.png"] = pp
    for f in ("viewer.html", "manifest.txt", "slot-mapping.csv"):
        p = os.path.join(dist, f)
        if os.path.isfile(p):
            payload[f] = p

    # 站点 SHA256SUMS
    lines = []
    for n in NAMES:
        if n in SITE_FRAGMENT:
            lines.append(f"{sha256[n]}  glb/{n}.part1+part2")
        else:
            lines.append(f"{sha256[n]}  glb/{n}.glb")

    entries = []
    changed = []
    for path, local in payload.items():
        data = local if isinstance(local, bytes) else open(local, "rb").read()
        if have.get(path) == blob_sha(data):
            continue
        b = call(f"{api}/git/blobs", tok, "POST", json.dumps(
            {"content": base64.b64encode(data).decode(), "encoding": "base64"}).encode())
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": b["sha"]})
        changed.append(path)
    sums = ("\n".join(lines) + "\n").encode()
    if have.get("SHA256SUMS.txt") != blob_sha(sums):
        b = call(f"{api}/git/blobs", tok, "POST", json.dumps(
            {"content": base64.b64encode(sums).decode(), "encoding": "base64"}).encode())
        entries.append({"path": "SHA256SUMS.txt", "mode": "100644", "type": "blob", "sha": b["sha"]})
        changed.append("SHA256SUMS.txt")

    if entries:
        t = call(f"{api}/git/trees", tok, "POST", json.dumps({"base_tree": head, "tree": entries}).encode())
        msg = a.message or f"assets: {a.tag}"
        c = call(f"{api}/git/commits", tok, "POST", json.dumps(
            {"message": msg, "tree": t["sha"], "parents": [head]}).encode())
        call(f"{api}/git/refs/heads/{a.branch}", tok, "PATCH", json.dumps({"sha": c["sha"], "force": False}).encode())
        assets_sha = c["sha"]
        print("assets commit", assets_sha, "changed", changed, flush=True)
    else:
        assets_sha = head
        print("assets unchanged", flush=True)

    # config commit：固定 commit + release_tag
    html, hmeta = get_text(api, "index.html", assets_sha, tok)
    cfg, cmeta = get_text(api, "tlrd.json", assets_sha, tok)
    old_tags = set(re.findall(r"ue5ea-models-all7-textured-v\d+-\d+", html + cfg))
    new_html = re.sub(r"tlrd@[0-9a-f]{7,40}", f"tlrd@{assets_sha[:8]}", html)
    for t in old_tags:
        new_html = new_html.replace(t, a.tag)
    d = json.loads(cfg)
    d["release_tag"] = a.tag
    d["subtitle"] = a.subtitle
    for m in d.get("models", []):
        n = m.get("name")
        if n in sha256:
            m["size"] = size[n]
            m["sha256"] = sha256[n]
        if n in SITE_FRAGMENT:
            m["parts"] = [f"{n}.part1", f"{n}.part2"]
            m["partSizes"] = [PART_SIZE, size[n] - PART_SIZE]
        if n == "LAPIN":
            m["note"] = "车辆贴图重建（车窗/徽标/轮胎/轮毂/刹车 512）"
            m["preview"] = "previews/LAPIN_front.png"
            m["previewBack"] = "previews/LAPIN_back.png"
    new_cfg = json.dumps(d, ensure_ascii=False, indent=1) + "\n"

    entries2 = []
    for path, text, meta in (("index.html", new_html, hmeta), ("tlrd.json", new_cfg, cmeta)):
        data = text.encode()
        if meta["sha"] != blob_sha(data):
            b = call(f"{api}/git/blobs", tok, "POST", json.dumps(
                {"content": base64.b64encode(data).decode(), "encoding": "base64"}).encode())
            entries2.append({"path": path, "mode": "100644", "type": "blob", "sha": b["sha"]})
    if entries2:
        t = call(f"{api}/git/trees", tok, "POST", json.dumps({"base_tree": assets_sha, "tree": entries2}).encode())
        c = call(f"{api}/git/commits", tok, "POST", json.dumps(
            {"message": f"config: release_tag {a.tag} + pin tlrd@{assets_sha[:8]}", "tree": t["sha"],
             "parents": [assets_sha]}).encode())
        call(f"{api}/git/refs/heads/{a.branch}", tok, "PATCH", json.dumps({"sha": c["sha"], "force": False}).encode())
        print("config commit", c["sha"], flush=True)
    else:
        print("config unchanged", flush=True)
    print(json.dumps({"assets_commit": assets_sha, "pinned": f"tlrd@{assets_sha[:8]}", "tag": a.tag}), flush=True)


if __name__ == "__main__":
    main()
