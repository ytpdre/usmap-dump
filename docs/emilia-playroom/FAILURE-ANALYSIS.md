# 失败分析与修复路径

本批次共 3 类未完成项，逐条给出证据、根因判断与后续修复方案。

## 1. 12 个动画未导出（AnimConverter NullReferenceException）

### 证据

```
[collect] anims=136 meshes=129 skels=118 loadErrs=0
[anim]    queued=136 total=136 ok=124 fail=12
[fail] EmiliasPLAYROOM/Content/day1/DAY1_LITO-REAL_mesh_Anim_2.DAY1_LITO-REAL_mesh_Anim_2
       :: NullReferenceException: Object reference not set to an instance of an object.
    at CUE4Parse_Conversion.Animations.AnimConverter.ConvertSequence(...)
```

### 根因判断（按可能性排序）

1. **目标骨架缺失或为 null**：`AnimConverter.ConvertSequence` 需要 `USkeleton` 来解析骨骼轨道映射。这 12 个序列的 `Skeleton` 引用可能指向未包含在本次容器内的 skeleton 包，或指向 VR/Other 分支资产。
2. **轨道数据为空**：UE5EA 对部分序列使用压缩轨道（ACL / AnimBoneCompression），若容器内缺少对应解码器，解出的 `CompressedData` 为 null，转换时必然空引用。
3. **Additive/Curve-only 序列**：day1 与 FirstPerson 目录下存在仅有曲线（curve）而无骨骼轨道、或 additive 引用父动画的序列，转换器不处理这类形态。

### 修复路径（按成本从低到高）

| 方案 | 做法 | 预期 |
|---|---|---|
| A | 在 `AnimConverter` 调用前判空：`sequence.Skeleton == null` 时，用同名 mesh 的 skeleton 强制绑定 | 可救回"骨架引用丢失"这一类，成本 1 次 CI 运行 |
| B | 打开 ACL 解码（CUE4Parse `diag-bindings` 已含 ACL 支持，检查 `CUE4PARSE_SKIP_NATIVE` 与 native 库是否正确链接） | 可救回"压缩轨道"这一类 |
| C | 绕过转换器，直接 dump 原始 `FRawAnimSequenceTrack`（骨骼名 + 关键帧 pos/quat/scale），自行写 psa | 100% 覆盖，但要自写序列化，工作量约半天 |
| D | 在 UE5 编辑器中直接打开容器，逐条导出 | 需要完整引擎环境，本环境不具备 |

**建议顺序**：先 A（一次 CI 即可验证），A 不解再做 B，仍不解再上 C。

## 2. retoc `to-legacy` 路线整体失败

### 证据

```
Extracted 856 (5142 failed) legacy assets
Error: Failed to find decompression method for shader
```

产出 1733 文件 / 24 MB，路径集中在 `FX/Niagara`(155)、`Engine_MaterialFunctions02`(59)、`NaturalBathroom/Materials`(46)、`TinyHouse/Materials`(42)、`SkylineRestaurant/Materials_Instances`(39)。

### 根因

- retoc 0.1.5 的 legacy 转换聚焦"恢复资产路径 + 已知压缩方法"，对 UE5EA 的 **shader code chunk** 无解压实现（日志已明说）。
- 12643 个 chunk 中大量为 `ShaderCode` 与 `BulkData`，恰好是 retoc 的盲区；`ExportBundleData` 部分才成功。
- 结论：这不是参数问题，是能力边界。该路线**已判定不可行**，不必再投入。

## 3. AtomGit 逐文件上传未完成（82/237）

### 证据

- 单文件 PUT 手工验证 200 成功，脚本化 200 成功
- 累计约 82 次后：`{"error_code":429,"error_code_name":"TOO_MANY_REQUESTS","error_message":"上传操作过于频繁，请稍后再试。"}`
- 等待约 25 分钟后仍 429；期间任何 `upload_url` 请求均失败

### 根因

账号级上传配额（约 80–100 次/时段），与速率无关——把间隔从 2s 放宽到 12s 依然在第 82 个附近被封。

### 已采取的规避

全量改为 2 个分卷对象（`emilia-anim.tar.gz.partaa` 25.4 MB 含全部 124 个 psa；`emilia-mesh.tar.gz.partaa` 199 KB 含全部 113 个 pskx），内容零缺失。逐文件 82 个对该 tag 保留，作为"可直接点选下载"的便利副本。

### 若仍要补全逐文件

- 分时段（每 20 分钟一批 40 个）慢速补齐剩余 155 个
- 或改用子账号 / 另一 token 分摊
- 或维持分卷形态（推荐，主交付已完整）

## 4. VR 端资源未提取

PC 端 `.ucas` 4.86 GB 已处理，VR 端 `.ucas` 3.76 GB 未进入导出流程。

**说明**：VR 与 PC 共用同一套导出器与映射文件，只需把 `pakDir` 指向 `123/VR/Windows/EmiliasPLAYROOM_VR/Content/Paks`，把 workflow 的 `MODE` 改成 `vr` 即可复用全部流程。未做的原因是容量与配额（VR ucas 3.76 GB 需要额外解包空间），不是技术障碍。

## 5. 环境侧遗留问题

| 问题 | 表现 | 处理 |
|---|---|---|
| 家目录配额间歇报错 | `Errno 122 Disk quota exceeded`，写 35 KB 也失败，dd 4 GiB 却成功 | 大文件放 `/tmp`；写产物前先清历史 temp |
| `/tmp` 会被环境回收 | 前期 `/tmp/w` 全部内容丢失，只剩 `/home/marvis/bin` 下 gh/retoc/Oodle | 工具与产物放 home，中间态放 `/tmp` |
| 回收站占配额 | `delete` 移入回收站不释放额度 | 需真正删除才回账 |
| `pip install pynacl` 无效 | `ModuleNotFoundError: nacl`（用户级 site-packages 路径问题） | 未使用，workflow 内直接 `gh` CLI 发布，绕过 secret 加密 |
