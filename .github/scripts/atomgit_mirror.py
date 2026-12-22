#!/usr/bin/env python3
"""Mirror GitHub Release assets of a tag to AtomGit Releases.

- Ensures target release exists on AtomGit (Bearer token).
- Skips assets already present with same size.
- Splits files > CHUNK bytes into <name>.chunkNNN and uploads sequentially,
  honoring AtomGit's known 502 behavior on large single puts.
- Retries with exponential backoff on 429/5xx.
- Emits MIRROR_SHA256SUMS.txt (per-chunk) and MIRROR_MANIFEST.tsv (per source file).
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

OWNER, REPO = "aztcd", "motion"
API = f"https://api.atomgit.com/api/v5/repos/{OWNER}/{REPO}"
TOKEN = os.environ["ATOMGIT_TOKEN"]
CHUNK = int(os.environ.get("CHUNK_BYTES", str(48 * 1024 * 1024)))
TAG = os.environ["TAG"]
SRC_DIR = os.environ.get("SRC_DIR", "dist")
STATE = os.environ.get("STATE_FILE", "mirror_state.json")


def req(url, method="GET", data=None, headers=None, timeout=600):
    h = {"Authorization": "Bearer " + TOKEN}
    if headers:
        h.update(headers)
    r = urllib.request.Request(url, method=method, data=data, headers=h)
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return f.status, f.read()


def api(path, method="GET", payload=None, retries=6):
    url = API + path
    body = None
    h = {}
    if payload is not None:
        body = json.dumps(payload).encode()
        h["Content-Type"] = "application/json"
    delay = 3
    for attempt in range(retries):
        try:
            code, raw = req(url, method, body, h)
            return code, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            msg = e.read()[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                print(f"  [retry {attempt+1}] {method} {path} -> {e.code} {msg}", flush=True)
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            raise RuntimeError(f"{method} {path} -> {e.code} {msg}") from None


def ensure_release(tag):
    code, js = api("/releases", "GET")
    if isinstance(js, list):
        for r in js:
            if r.get("tag_name") == tag:
                return r
    try:
        code, js = api(f"/releases/tags/{urllib.parse.quote(tag)}", "GET")
        return js
    except RuntimeError as e:
        if "404" not in str(e):
            raise
    code, js = api("/releases", "POST", {
        "tag_name": tag, "name": tag,
        "body": f"AtomGit mirror of GitHub release {tag} (auto-synced).",
        "target_commitish": "main",
    })
    print(f"created release {tag} -> {code}", flush=True)
    return js


def list_assets(tag):
    out = {}
    page = 1
    while True:
        code, js = api(f"/releases/{urllib.parse.quote(tag)}/attach_files?page={page}&per_page=100", "GET")
        items = js if isinstance(js, list) else js.get("assets", [])
        if not items:
            break
        for a in items:
            out[a.get("name")] = a
        if len(items) < 100:
            break
        page += 1
    return out


def upload(tag, path, name, retries=6):
    size = os.path.getsize(path)
    delay = 5
    for attempt in range(retries):
        try:
            q = urllib.parse.urlencode({"file_name": name})
            code, js = api(f"/releases/{urllib.parse.quote(tag)}/upload_url?{q}", "GET")
            url = js.get("url") or js.get("upload_url")
            headers = dict(js.get("headers") or {})
            headers.setdefault("Content-Type", "application/octet-stream")
            headers.pop("Expect", None)
            with open(path, "rb") as f:
                data = f.read()
            code, _ = req(url, "PUT", data, headers)
            print(f"  uploaded {name} ({size} B) -> {code}", flush=True)
            return True
        except Exception as e:  # noqa: BLE001
            if attempt == retries - 1:
                print(f"  FAILED {name} after {retries}: {e}", flush=True)
                return False
            print(f"  [retry {attempt+1}] {name}: {e}", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 90)
    return False


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    files = sorted(os.listdir(SRC_DIR))
    if not files:
        print("no source assets", flush=True)
        return 1
    ensure_release(TAG)
    existing = list_assets(TAG)
    print(f"existing assets on {TAG}: {len(existing)}", flush=True)

    manifest, sums = [], []
    for fn in files:
        p = os.path.join(SRC_DIR, fn)
        if not os.path.isfile(p):
            continue
        size = os.path.getsize(p)
        digest = sha256(p)
        manifest.append((fn, size, digest))
        if size <= CHUNK:
            ex = existing.get(fn)
            if ex and (ex.get("size") or 0) == size:
                print(f"skip {fn} (already present)", flush=True)
                sums.append(f"{digest}  {fn}")
                continue
            if upload(TAG, p, fn):
                sums.append(f"{digest}  {fn}")
            continue
        n = (size + CHUNK - 1) // CHUNK
        for i in range(n):
            cname = f"{fn}.chunk{i:03d}"
            start = i * CHUNK
            ex = existing.get(cname)
            csize = min(CHUNK, size - start)
            if ex and (ex.get("size") or 0) == csize:
                print(f"skip {cname} (already present)", flush=True)
                with open(p, "rb") as f:
                    f.seek(start)
                    sums.append(f"{hashlib.sha256(f.read(csize)).hexdigest()}  {cname}")
                continue
            tmp = os.path.join("/tmp", cname)
            with open(p, "rb") as f, open(tmp, "wb") as o:
                f.seek(start)
                o.write(f.read(csize))
            cdig = sha256(tmp)
            ok = upload(TAG, tmp, cname)
            if ok:
                sums.append(f"{cdig}  {cname}")
            os.remove(tmp)
            if not ok:
                print(f"chunk upload failed: {cname}", flush=True)

    os.makedirs("mirror_out", exist_ok=True)
    with open("mirror_out/MIRROR_SHA256SUMS.txt", "w") as f:
        f.write("\n".join(sums) + "\n")
    with open("mirror_out/MIRROR_MANIFEST.tsv", "w") as f:
        f.write("file\tbytes\tsha256\tchunked\n")
        for fn, size, digest in manifest:
            f.write(f"{fn}\t{size}\t{digest}\t{'yes' if size > CHUNK else 'no'}\n")
    for mn in ("MIRROR_SHA256SUMS.txt", "MIRROR_MANIFEST.tsv"):
        upload(TAG, os.path.join("mirror_out", mn), mn)
    print(f"mirror done: files={len(manifest)} uploaded_lines={len(sums)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
