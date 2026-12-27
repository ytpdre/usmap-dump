#!/usr/bin/env python3
"""把 dist/ 交付物发布到 GitHub Release（幂等）。"""
import argparse, hashlib, json, os, sys, urllib.error, urllib.request

UA = {"User-Agent": "ue5ea-ci-publisher"}
FILES = ["HARUNA.glb", "MOMO.glb", "YUI.glb", "MIKAN.glb", "YAMI.glb", "TIA.glb", "LAPIN.glb",
         "viewer.html", "slot-mapping.csv", "SHA256SUMS.txt", "manifest.txt"]


def req(url, token, method="GET", data=None, ctype="application/json", accept="application/vnd.github+json"):
    h = dict(UA)
    h["Authorization"] = "Bearer " + token
    h["Accept"] = accept
    if data is not None:
        h["Content-Type"] = ctype
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    with urllib.request.urlopen(r) as resp:
        body = resp.read()
    return json.loads(body) if body else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    ap.add_argument("--tag", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--notes-file", default="")
    ap.add_argument("--dist", default="dist")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    a = ap.parse_args()
    api = f"https://api.github.com/repos/{a.repo}"
    try:
        rel = req(f"{api}/releases/tags/{a.tag}", a.token)
        print("release exists", rel["id"], flush=True)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        body = json.dumps({"tag_name": a.tag, "name": a.title or a.tag,
                           "body": open(a.notes_file, encoding="utf-8").read() if a.notes_file else "",
                           "draft": False, "prerelease": False}).encode()
        rel = req(f"{api}/releases", a.token, "POST", body)
        print("release created", rel["id"], flush=True)

    have = {x["name"]: x for x in rel.get("assets", [])}
    want = [f for f in FILES if os.path.isfile(os.path.join(a.dist, f))]
    want += sorted(f for f in os.listdir(a.dist) if f.endswith(".zip"))
    for name in want:
        p = os.path.join(a.dist, name)
        if name in have:
            print(f"skip existing {name}", flush=True)
            continue
        up = rel["upload_url"].split("{")[0] + f"?name={urllib.parse.quote(name)}"
        data = open(p, "rb").read()
        req(up, a.token, "POST", data, "application/octet-stream", "application/vnd.github+json")
        print(f"uploaded {name} {len(data)}", flush=True)

    rel = req(f"{api}/releases/tags/{a.tag}", a.token)
    local = {f: hashlib.sha256(open(os.path.join(a.dist, f), "rb").read()).hexdigest()
             for f in want}
    bad = []
    for x in rel.get("assets", []):
        if x["name"] in local:
            dg = (x.get("digest") or "").replace("sha256:", "")
            if dg and dg != local[x["name"]]:
                bad.append((x["name"], dg, local[x["name"]]))
    print(json.dumps({"assets": [x["name"] for x in rel.get("assets", [])],
                      "digest_mismatch": bad}, ensure_ascii=False), flush=True)
    if bad:
        sys.exit("digest 不一致")


if __name__ == "__main__":
    import urllib.parse
    main()
