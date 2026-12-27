#!/usr/bin/env python3
"""把 dist/ 交付物镜像到 AtomGit Release（幂等）。API 走 v5；上传地址由 upload_url 接口返回。"""
import argparse, json, os, sys, urllib.error, urllib.parse, urllib.request

UA = {"User-Agent": "ue5ea-ci-mirror"}
FILES = ["HARUNA.glb", "MOMO.glb", "YUI.glb", "MIKAN.glb", "YAMI.glb", "TIA.glb", "LAPIN.glb",
         "viewer.html", "slot-mapping.csv", "SHA256SUMS.txt", "manifest.txt"]
BASE = "https://atomgit.com/api/v5"


def call(url, token, method="GET", data=None, ctype="application/json", extra=None):
    h = dict(UA)
    h["Authorization"] = "Bearer " + token
    h["Accept"] = "application/json"
    if data is not None:
        h["Content-Type"] = ctype
    if extra:
        h.update(extra)
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(r) as resp:
        body = resp.read()
    return json.loads(body) if body else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="aztcd/motion")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--notes-file", default="")
    ap.add_argument("--dist", default="dist")
    ap.add_argument("--token", default=os.environ.get("ATOMGIT_TOKEN", ""))
    a = ap.parse_args()
    if not a.token:
        sys.exit("缺少 ATOMGIT_TOKEN")
    api = f"{BASE}/repos/{a.repo}"

    try:
        rel = call(f"{api}/releases/tags/{a.tag}", a.token)
        print("release exists", flush=True)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        try:
            head = call(f"{api}/branches/main", a.token)["commit"]["id"]
        except Exception:
            head = "main"
        note = open(a.notes_file, encoding="utf-8").read() if a.notes_file else ""
        if not note.strip():
            note = (a.title or a.tag) + "\n\nUE5EA 七模型带贴图 GLB（CI 构建，含 LAPIN 语义贴图重建）；几何与基线一致。"
        body = json.dumps({"tag_name": a.tag, "name": a.title or a.tag,
                           "body": note,
                           "target_commitish": head}, ensure_ascii=False).encode()
        try:
            rel = call(f"{api}/releases", a.token, "POST", body)
        except urllib.error.HTTPError as e:
            print("create release fail", e.code, e.read()[:400], flush=True)
            raise
        print("release created", flush=True)

    assets = {x.get("name"): x for x in (rel.get("assets") or [])}
    # AtomGit 会为 tag 自动生成同名源码包（<tag>.zip），整包必须改名上传，避免被 skip 成源码包
    pairs = [(f, f) for f in FILES if os.path.isfile(os.path.join(a.dist, f))]
    for f in sorted(x for x in os.listdir(a.dist) if x.endswith(".zip")):
        remote = f if f.startswith("ue5ea-all7-previews-") else f"{a.tag}-bundle.zip"
        pairs.append((f, remote))
    for src, name in pairs:
        if name in assets:
            print(f"skip existing {name}", flush=True)
            continue
        p = os.path.join(a.dist, src)
        q = f"{api}/releases/{urllib.parse.quote(a.tag)}/upload_url?file_name={urllib.parse.quote(name)}"
        try:
            slot = call(q, a.token)
        except urllib.error.HTTPError as e:
            print(f"upload_url fail {name} {e.code}", flush=True)
            raise
        url = slot.get("url")
        headers = slot.get("headers") or {}
        data = open(p, "rb").read()
        r = urllib.request.Request(url, data=data, headers={**UA, **headers}, method="PUT")
        with urllib.request.urlopen(r) as resp:
            print(f"uploaded {name} {len(data)} -> {resp.status}", flush=True)

    rel = call(f"{api}/releases/tags/{a.tag}", a.token)
    print(json.dumps({"assets": [x.get("name") for x in (rel.get("assets") or [])]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
