#!/usr/bin/env bash
# emilia-cli — Emilia's PLAYROOM 资产流水线命令行封装
# 用法: emilia.sh <fetch|join|convert|verify|mirror> [args...]
set -uo pipefail

REPO="${EMILIA_REPO:-ytpdre/usmap-dump}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

die() { echo "error: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || die "missing command: $1"; }

cmd_fetch() {
  local tag="${1:?tag}" dir="${2:-dist}"
  need gh
  mkdir -p "$dir"
  gh release download "$tag" -R "$REPO" -D "$dir" --clobber
  echo "fetched $(find "$dir" -type f | wc -l) file(s) -> $dir"
}

cmd_join() {
  # join <dir> <pattern> <outfile>  — 按文件名排序拼接分卷并校验
  local dir="${1:?dir}" pattern="${2:?pattern}" out="${3:?out}"
  local parts
  parts=$(ls "$dir"/$pattern 2>/dev/null | sort)
  [ -n "$parts" ] || die "no parts matched $dir/$pattern"
  cat $parts > "$out"
  echo "joined $(echo "$parts" | wc -l) part(s) -> $out ($(stat -c%s "$out") B)"
  sha256sum "$out"
}

cmd_convert() {
  local ext="${1:?ext dir}" out="${2:-out/gltf}"; shift 2 || true
  need python3
  mkdir -p "$out"
  python3 "$ROOT/tools/gltf/convert.py" --psk-dir "$ext" --psa-dir "$ext" --out "$out" "$@"
}

cmd_verify() {
  local dir="${1:-out/gltf}"
  python3 - "$dir" <<'PY'
import glob, json, os, struct, sys
root = sys.argv[1]
rows = []
for p in sorted(glob.glob(os.path.join(root, '**/*.glb'), recursive=True)):
    with open(p, 'rb') as f:
        struct.unpack('<III', f.read(12))
        clen, _ = struct.unpack('<II', f.read(8))
        js = json.loads(f.read(clen).decode('utf-8'))
    verts = tris = 0
    for m in js.get('meshes', []):
        for pr in m.get('primitives', []):
            verts += js['accessors'][pr['attributes']['POSITION']]['count']
            if 'indices' in pr:
                tris += js['accessors'][pr['indices']]['count'] // 3
    rows.append((os.path.relpath(p, root), os.path.getsize(p), verts, tris,
                 len(js.get('images', [])), len(js.get('animations', []))))
print(f'glb={len(rows)} zero_vert={sum(1 for r in rows if r[2]==0)}')
print(f'triangles={sum(r[3] for r in rows)} with_images={sum(1 for r in rows if r[4]>0)}')
for r in sorted(rows, key=lambda x: -x[3])[:5]:
    print('TOP', r)
PY
}

cmd_mirror() {
  local tag="${1:?tag}" src="${2:-dist}"
  [ -n "${ATOMGIT_TOKEN:-}" ] || die "ATOMGIT_TOKEN not set (env only, never commit)"
  TAG="$tag" SRC_DIR="$src" python3 "$ROOT/.github/scripts/atomgit_mirror.py"
  echo "--- MIRROR_MANIFEST.tsv ---"
  cat mirror_out/MIRROR_MANIFEST.tsv 2>/dev/null | head -20
}

case "${1:-}" in
  fetch)   shift; cmd_fetch "$@" ;;
  join)    shift; cmd_join "$@" ;;
  convert) shift; cmd_convert "$@" ;;
  verify)  shift; cmd_verify "$@" ;;
  mirror)  shift; cmd_mirror "$@" ;;
  *) sed -n '2,4p' "$0"; exit 2 ;;
esac
