import json, os, sys, time, urllib.request

TOKEN = os.environ["GH_TOKEN"]
OUT = sys.argv[1] if len(sys.argv) > 1 else "/opt/tg"
REPO = "ytpdre/usmap-dump"
GROUPS = [
    ("tg-archive00", "CV.001"),
    ("tg-archive2", "CV.002"),
    ("tg-archive1", "CV.003"),
]


def api(u, tries=3):
    for i in range(tries):
        try:
            r = urllib.request.Request(
                u,
                headers={
                    "Authorization": f"Bearer {TOKEN}",
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "marvis",
                },
            )
            return json.loads(urllib.request.urlopen(r, timeout=120).read())
        except Exception as e:
            print("api retry", i, e, flush=True)
            time.sleep(5)
    raise SystemExit("api failed " + u)


def dl(url, dst, tries=4):
    for i in range(tries):
        try:
            r = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {TOKEN}",
                    "Accept": "application/octet-stream",
                    "User-Agent": "marvis",
                },
            )
            with urllib.request.urlopen(r, timeout=600) as x, open(dst, "ab") as f:
                got = 0
                while True:
                    b = x.read(1 << 22)
                    if not b:
                        break
                    f.write(b)
                    got += len(b)
            return got
        except Exception as e:
            print("dl retry", i, e, flush=True)
            # truncate back to what we had is hard; restart file for this asset
            raise
    raise SystemExit("download failed")


os.makedirs(OUT, exist_ok=True)
for tag, name in GROUPS:
    rel = api(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}")
    assets = sorted(rel["assets"], key=lambda a: a["name"])
    dst = os.path.join(OUT, name + ".tgz")
    if os.path.exists(dst):
        os.remove(dst)
    for a in assets:
        print("fetch", a["name"], a["size"], flush=True)
        got = dl(a["url"], dst)
        print("  got", got, flush=True)
    print("joined", dst, os.path.getsize(dst), flush=True)
print("ALL DONE", flush=True)
