# 技术报告：从 UE5EA Zen/IoStore 容器提取人物动画与模型

## 1. 源包构成

| 分卷 | GitHub Tag | 资产名 | 字节 |
|---|---|---|---|
| 1 | `tg-archive00` | `...CV.001.tgz.part000` | 1,992,294,400 |
| 2 | `tg-archive00` | `...CV.001.tgz.part001` | 1,678,316,168 |
| 3 | `tg-archive2` | `...CV.002.tgz.part000` | 1,992,294,400 |
| 4 | `tg-archive2` | `...CV.002.tgz.part001` | 1,678,317,106 |
| 5 | `tg-archive1` | `...CV.003`（单文件） | 1,428,341,734 |
| 合计 | | | 8,769,563,808 ≈ 8.76 GB |

每个 `.tgz.partXXX/partYYY` 是一路 **gzip+tar 流**，内含一个 3,670,016,000 字节的 7z 分卷；CV.003 是第三个 7z 卷。三段拼成 `game.7z.001/002/003` 即为完整归档。

## 2. 下载策略

直连 GitHub 约 63 KB/s，不可用。采用多镜像 + HTTP Range 分段并发：

- `https://github.fxxk.dedyn.io/`（实测 4.7–5.5 MB/s）
- `https://gh.jsdelivr.fyi/`（实测 4.7–5.5 MB/s）
- `https://cors.isteed.cc/`
- `gh-proxy.com`（429 限流）、`ghproxy.net`（慢）已排除

每 8 MB 一段、24 线程、单段 30 次重试、失败自动跨镜像切换。

## 3. 解包

```bash
# 1) gzip 流分卷合并后直接解 tar，不做中间落盘
cat CV.001.tgz.part000 CV.001.tgz.part001 | tar -xz      # 得到 7z 第 1 卷
cat CV.002.tgz.part000 CV.002.tgz.part001 | tar -xz      # 得到 7z 第 2 卷
# 2) 拼成 game.7z.001/002/003（7z 卷不接受改名，必须按序号命名）
# 3) 只解 Paks，避免 9.09GB 全量解压撑爆 40G 根盘
7zz x pk/game.7z.001 -o/tmp/w -p"https://t.me/HYCF001" "*/Content/Paks/*"
```

归档属性：`Type = 7z`、`Method = LZMA2:18 BCJ 7zAES`、`Solid = +`、`Volumes = 3`、73 个条目、解压总量 9.09 GB。

关键 Paks：

| 文件 | 字节 |
|---|---|
| `123/PC/.../EmiliasPLAYROOM-Windows.ucas` | 4,855,605,664 |
| `123/VR/.../EmiliasPLAYROOM_VR-Windows.ucas` | 3,757,635,456 |
| PC `.pak` / `.utoc` | 12,526,615 / 3,398,661 |
| PC `global.ucas` / `global.utoc` | 1,618,576 / 503 |

## 4. 容器解析

`retoc info EmiliasPLAYROOM-Windows.utoc`：

```
container_flags: Compressed | Indexed
version: PerfectHashWithOverflow
mount_point: ../../../ 
chunks: 12643
packages: 5998
container_header_version: Some(LocalizedPackages)
compression_methods: [Oodle]
```

要点：

- 索引是 **chunk hash 级**（12643 条），不含资产路径，必须 `to-legacy` 才能恢复路径。
- 压缩算法 **Oodle**，需要 `liboo2corelinux64.so.9`。retoc 期望的库哈希：
  `ed7e98f70be1254a80644efd3ae442ff61f854a2fe9debb0b978b95289884e9c`
  取自 `WorkingRobot/OodleUE` 的 `Sdks/2.9.10/lib/Linux/liboo2corelinux64.so.9`，校验通过后放于 retoc 同目录。

## 5. 两条技术路线的实测对比

### 5.1 retoc `to-legacy`（失败）

```
retoc to-legacy <PAKS> /tmp/w/legacy
→ Extracted 856 (5142 failed) legacy assets
→ Error: Failed to find decompression method for shader
```

产出 1733 个文件 / 24 MB，路径分布集中在 `FX/Niagara`(155)、`Engine_MaterialFunctions02`(59)、`Materials`(46) 等**材质与特效类**；人物骨骼网格与动画序列基本未成功。结论：retoc 0.1.5 对 UE5EA 的 shader/bulk data 支持不足，不适合作为主路径。

### 5.2 CUE4Parse + Ue5eaExport（成功）

在 GitHub Actions（`ubuntu-latest`、.NET 10）中执行：

1. 取 IoStore 容器（`.utoc/.ucas/.pak`）
2. clone `ytpdre/CUE4Parse`（分支 `diag-bindings`，含 UE5EA 适配）
3. 构建 `tools/Ue5eaExport`（`CUE4PARSE_SKIP_NATIVE=1`）
4. `Ue5eaExport <pakDir> <usmapPath> <outDir>` 导出

映射文件：`Mappings/MyProject-5.0.0-16433597.usmap`（243,244 字节），引擎版本锁定 `GAME_UE5_0`。

导出统计（run 7）：

```
[collect] anims=136 meshes=129 skels=118 loadErrs=0
[anim]    queued=136 total=136 ok=124 fail=12
[mesh]    queued=247 total=247 ok=113 (ActorX 路径)
[done]    filesize=245MB elapsed=0.8min
```

格式选择：动画统一 ActorX `.psa`；模型由 `Gltf2` 改为 `ActorX .pskx` —— 这是关键决策，`.pskx` 保留原始骨骼层级，`.psa` 可直接挂载，避免 GLB 转换器在 UE5EA 骨骼数据上的空引用。

## 6. CI 流水线（`.github/workflows/emilia-extract.yml`）

```
Fetch IoStore container → Build exporter → Run → Package → Publish to GitHub Release → Upload artifact
```

- 打包：`tar czf - -C out . | split -b 90m - pkg/emilia-${MODE}-${GITHUB_RUN_NUMBER}.tar.gz.part`
- 校验：`sha256sum * > SHA256SUMS.txt`
- 发布：`gh release create <tag> pkg/* --notes ...`

## 7. 上传与校验

### GitHub

`POST /repos/{owner}/{repo}/releases` 建 tag → `POST https://uploads.github.com/repos/{owner}/{repo}/releases/{id}/assets?name=...` 逐文件。校验用 API 返回的 `size` 与 `digest`（去掉 `sha256:` 前缀）。

### AtomGit（v5 API）

- Release 响应**不带数字 id**，不能套 GitHub 的 `upload_url` 模板
- 附件：`GET /repos/{owner}/{repo}/releases/{tag}/upload_url?file_name=...` 拿预签名 `url` + `headers`，再 `PUT`（headers 必须原样带回，含 `x-obs-callback`）
- 平台会为 tag 自动生成 `.zip/.tar.gz/.tar.bz2/.tar` 四个源码包，交付物要用不冲突的名字
- **硬性限流**：约 80 次附件上传后触发 `429 TOO_MANY_REQUESTS`，恢复需 20 分钟以上

实测结果：237 个文件中 82 个逐文件上传成功，触发限流后改为 **2 个全量分卷**方案（动画 25.4 MB + 模型 199 KB），内容零缺失，抽样下载 sha256 与本地一致（`6614c7c7...`）。

## 8. 环境与磁盘

- 主机：TencentOS Server 4.6 / kernel 6.6.119-49.20.tl4.x86_64
- `/` overlay 40G（可用约 8.4G）、`/home/marvis` CFS 20T（挂载层显示 6.3T 可用）
- 家目录存在**间歇性目录配额**：写入时会突然 `Errno 122 Disk quota exceeded`，实测单次 4 GiB dd 可通过；配额释放存在延迟
- 结论：大文件（下载、解包、分卷）一律放 `/tmp`（overlay 盘），只把最终小产物写回 workspace；CFS 的 6T 余量适合长期留存与打包，不适合高频随机写的大文件中间态

## 9. 工具清单

| 工具 | 版本/来源 | 用途 |
|---|---|---|
| `retoc` | 0.1.5（`retoc_cli-x86_64-unknown-linux-gnu`） | IoStore 容器解析（info/list/to-legacy） |
| `liboo2corelinux64.so.9` | OodleUE SDK 2.9.10 | Oodle 解压 |
| `CUE4Parse` | `ytpdre` fork，`diag-bindings` | 主提取引擎 |
| `Ue5eaExport` | CUE4Parse `tools/` | psa/pskx 导出器 |
| `7zz` | 7-Zip 23.01 | 分卷解包 |
| `gh` | 2.108.0 | Release 发布 |
| curl + Range | 系统自带 | 多镜像分段下载 |
