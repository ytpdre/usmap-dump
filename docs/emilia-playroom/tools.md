# Emilia's PLAYROOM — 工具链与 CLI（2026-12-23）

本文档说明当前可复现的导出/转换/发布链路，以及新增的 AtomGit 镜像 CLI。
所有命令均可直接在 GitHub Actions runner 或本地 Linux 环境执行。

## 1. 仓库与镜像站

| 用途 | 地址 |
| --- | --- |
| GitHub 主仓 | `https://github.com/ytpdre/usmap-dump` |
| AtomGit 镜像仓 | `https://atomgit.com/aztcd/motion` |
| AtomGit raw 文档 | `https://raw.atomgit.com/aztcd/motion/raw/main/docs/emilia-playroom/tools.md` |
| AtomGit raw 脚本 | `https://raw.atomgit.com/aztcd/motion/raw/main/.github/scripts/atomgit_mirror.py` |

## 2. 流水线阶段

| 阶段 | 入口 | 产物 | Release |
| --- | --- | --- | --- |
| pak 提取（动画/网格/骨架） | `.github/workflows/emilia-extract.yml` | `.psa` / `.psk` / `.pskx` | `emilia-export-15` 等 |
| GLB 转换（psk+psa+贴图） | `.github/workflows/emilia-gltf-v4.yml` | 262 GLB、viewer、报告 | `emilia-gltf-v4-20261222` |
| 预览渲染 | `.github/workflows/emilia-preview.yml` | PNG 预览 | 同上 |
| 双端镜像 | `.github/workflows/emilia-mirror.yml` | AtomGit 同名 Release | 自动 |

## 3. CLI

### 3.1 本地 GLB 转换

```bash
python3 tools/gltf/convert.py \
  --psk-dir ext --psa-dir ext --tex-dir outwebp \
  --out out/gltf --workers 4 --no-viewer

python3 tools/gltf/render_tex.py out/gltf/xxx.glb preview.png 520 680 20
```

`convert.py` 会递归扫描 `**/*.psk*` 与 `**/*.psa`，按文件名配对网格与动画，生成 `manifest.json`。

### 3.2 AtomGit 镜像 CLI

脚本：`.github/scripts/atomgit_mirror.py`，也可作为命令行工具使用。

```bash
export ATOMGIT_TOKEN=***          # 只从环境变量读取，禁止写入仓库
export TAG=emilia-gltf-v4-20261222
export SRC_DIR=dist               # 待上传目录
export CHUNK_BYTES=$((48*1024*1024))
python3 .github/scripts/atomgit_mirror.py
```

行为说明：

- 目标 Release 不存在则自动创建；已存在则复用。
- 单文件 ≤ `CHUNK_BYTES` 直接 PUT；大于该值自动切成 `<name>.chunkNNN` 顺序上传。
- 已存在且 size 一致的远端资产自动跳过，可安全重跑。
- 429/5xx 指数退避重试。
- 结束生成 `MIRROR_SHA256SUMS.txt`（逐片）与 `MIRROR_MANIFEST.tsv`（源文件 size/sha256/是否切片），一并上传。

### 3.3 触发镜像

```bash
gh workflow run emilia-mirror.yml \
  -f tags=emilia-gltf-v4-20261222,emilia-export-15 \
  -f chunk_mb=48
```

## 4. AtomGit API 要点（实测）

| 动作 | 方法与路径 |
| --- | --- |
| 授权 | `Authorization: Bearer <token>`（`token` 前缀返回 401） |
| 列 Release | `GET /api/v5/repos/{owner}/{repo}/releases` |
| 取单 Release（含 assets） | `GET /api/v5/repos/{owner}/{repo}/releases/tags/{tag}` |
| 取上传地址 | `GET /api/v5/repos/{owner}/{repo}/releases/{tag}/upload_url?file_name=...` |
| 上传 | 对返回 `url` 带 `headers` 执行 `PUT --data-binary` |
| 删除附件 | `DELETE /releases/{tag}/attach_files/{id}` |

注意：`/releases/{tag}/attach_files` 作为列表接口会 404；列资产必须走 `/releases/tags/{tag}`。
平台会为同名 tag 自动生成 `.zip/.tar.gz/.tar.bz2/.tar` 源码包，交付包名需避开同名。

## 5. 大文件策略

- 单次 PUT 超过 200MB 在本环境多次 502，48MB 分片稳定。
- 分片后保留 `MIRROR_MANIFEST.tsv`，消费方按 chunk 顺序拼接并校验 sha256。

## 6. 计数器基线（2026-12-23）

| 项 | 数量 | 状态 |
| --- | --- | --- |
| AnimSequence | 134（收集口径 136） | 124 成功 / 12 失败 |
| SkeletalMesh | 129 | 127 GLB 导出成功 |
| Skeleton | 118 | 113 骨架导出 |
| StaticMesh | 1104 | 未导出 |
| MorphTarget | 4663 | 未导出 |
| SoundWave | 220 | 未导出 |
| Texture2D | 1935 | 已转 WebP 并入 GLB |

## 7. UE5 版本探测（关键）

`EmiExport` 在 `forcedGame` 为空时自动探测为 `GAME_UE5_EA_Legacy`，该版本下 5969 个 uasset 全部
`VersionException: Read size is bigger than remaining archive length`，导出计数恒为 0。
显式指定 `game=GAME_UE5_1` 后同一份 pak 正常加载：
`[collect] anims=136 meshes=129 skels=118 loadErrs=0`，`[counts] static=1104 sound=220 morph=4663`。
因此所有导出作业必须显式传 `game=GAME_UE5_1`，不要依赖自动探测。

## 8. VR 归档限制

`tg-archive00/1/2` 的 VR 分卷拼出 `VR.tgz` 后逐卷解出三个 7z 分卷
（`...全CV.001` 3,670,016,000 B、`.002` 3,670,016,000 B、`.003` 1,428,341,734 B），
`7z l` 显示 `Method = LZMA2:18 BCJ 7zAES`，即整包 AES 加密，无密码无法取出 VR 的
`.ucas/.utoc/.pak`。VR 资产需另找明文包源，不能由该归档导出。

## 9. extra 模式

`mode=extra` 一次完成 StaticMesh + SoundWave + MorphTarget 三类导出，
避免重复下载 4.8GB ucas；输出 `out/static`、`out/sound`（含 `sound_index.tsv`）、
`out/morph`（含 `morph_by_mesh.tsv`、`morph_targets.tsv`）。
