# Akari HD2 Mod -> GLB

GitHub Actions pipeline that turns the IAS Stingray patch bundle into skinned glTF (`.glb`)
files without any manual step.

## Pipeline

`.github/workflows/akari-glb.yml` (manual dispatch or push touching this folder):

1. `prepare_data.py` downloads nothing itself - the workflow pulls
   `Akari_HD2Mod_IAS.zip` from AtomGit, then this script unwraps the nested per-variant
   zips and copies `Addon/*` into `<variant>/data/` so srkit sees a loose layout.
2. `.deps/srkit` is cloned from `deepseekv41flash/hd2-srkit` and used as the parser
   (`SRKIT_PATH` env var, defaults to `<repo>/.deps/srkit`).
3. `export_akari.py <data_dir> <out.glb> [texture_dir]` writes one GLB per variant with
   per-mesh skeletons, `JOINTS_0`/`WEIGHTS_0`, `inverseBindMatrices` and embedded BC7 albedo.
4. `render.py` produces a software-rasterized preview per variant.
5. `check_glb.py` validates the container, `check_skin.py` validates
   `world(joint) @ IBM = I`, weight sums and joint ranges.
6. Artifacts are always uploaded; a release is created only when `release_tag` is given.

## Requirements

Python 3.13 with `numpy`, `pillow`, `texture2ddecoder`. The workflow installs them.

## Notes

- `texture2ddecoder.decode_bc7()` returns **BGRA**. The exporter swaps R and B right after
  decode; skipping that makes every texture red/blue swapped and turns pink armour purple.
- The patch carries no normal/roughness detail and no animation curves, so the GLBs ship
  bind pose with a base-colour texture plus a flat normal placeholder.
