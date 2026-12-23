# EmiExport CLI

导出 `EmiliasPLAYROOM-Windows` IoStore 包的命令行工具（CUE4Parse `diag-bindings` 分支）。

## 下载

- GitHub: `https://github.com/ytpdre/usmap-dump/releases/tag/emilia-cli-v1-20261223`
- AtomGit: `https://atomgit.com/aztcd/motion/releases/tag/emilia-cli-v1-20261223`（文件名 `EmiExport_CLI_v1.tar.gz`，与平台自动生成的源码包区分）
- 镜像加速（GitHub Release 直连约 63KB/s，镜像可达 4.7–5.5MB/s）：
  - `https://github.fxxk.dedyn.io/https://github.com/ytpdre/usmap-dump/releases/download/<tag>/<file>`
  - `https://gh.jsdelivr.fyi/https://github.com/...`
  - `https://cors.isteed.cc/https://github.com/...`

本包 SHA256：`a01ec39f06845bb8fc1d6353ac28e51d03d59aca3c9d6738ebe2b84bfc87e63a`

## 用法

```
dotnet run --project EmiExport.csproj -c Release -- \
  <pakDir> <usmap> <outDir> <mode> [limit] [filter] [game]
```

| 参数 | 说明 |
| --- | --- |
| pakDir | pak/ucas/utoc 所在目录 |
| usmap | 该构建的 mappings（本作为 `MyProject-5.0.0-16433597.usmap`） |
| outDir | 输出目录 |
| mode | `gameprobe` / `probe` / `meshdiag` / `static` / `staticall` / `sound` / `soundall` / `morph` / `morphall`；其它值 = 全量 |
| limit | 最大对象数，0 = 不限 |
| filter | 包路径子串过滤 |
| game | 强制 EGame；本作必须为 `GAME_UE5_1`，留空会退化为 `GAME_UE5_EA_Legacy` 导致全部加载失败 |

## 实测模式

| mode | 结果 |
| --- | --- |
| `gameprobe` | 自动选出 `GAME_UE5_1`（`ok=12`） |
| `probe` | `anims=136 meshes=129 skels=118 loadErrs=0`，`static=1104 sound=220 morph=4663` |
| 全量 | 127 网格 glTF + 135 动画 glTF，另有 PSK/PSA 与贴图 |

## 已知限制

见 [STATUS-20261223.md](STATUS-20261223.md)：StaticMesh / SoundWave / MorphTarget 因映射版本（5.0 vs 资产 5.1）全部取不到属性数据。
