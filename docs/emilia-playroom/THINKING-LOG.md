# 思考与决策轨迹

按时间顺序记录本次任务中每一次关键判断：**看到什么 → 判断什么 → 做了什么 → 结论**。失败的尝试全部保留，因为它们决定了后续路径。

## 阶段一：环境勘察

**观察**：初始 shell 工作目录为空，仅有 `output/` 与 `temp/`。

**判断**：需要先建立工具基线，不能假设任何工具存在。

**动作**：逐项探测 → `gh`、`atomgit`、`dotnet`、`7zz`、`git`、`jq`、`aria2c`、`blender`、`cargo` 全部缺失；`python3 3.11.6`、`curl`、`wget`、`unzip`、`xz`、`zstd`、`node`、`gcc`、`make` 可用。

**结论**：所有额外工具必须自建；下载器用 Python + curl 组合，解包用 7zz（自取二进制）。

## 阶段二：容量判断（这条贯穿全程）

**观察**：`/` overlay 40G，实际可用约 19G 起步并持续下降；`/home/marvis` 是 CFS，显示 20T / 6.4T 可用。

**判断**：先试写 `/home/marvis` 大文件 → 立刻 `Disk quota exceeded`。说明挂载层容量不等于可用配额。

**动作**：把全部大文件操作迁到 `/tmp/w`，家目录只留脚本与产物。

**结论**：CFS 的 6T 余量是"挂载视角"，用户级目录配额才是真实限制；40G 根盘可用于中间态。这条判断后来反复验证——凡是图省事往 home 写大文件，必然卡死。

## 阶段三：下载

**观察**：GitHub 直连 63 KB/s，8.76 GB 需要 30 小时以上，不可行。

**判断**：需要镜像。测试 `gh-proxy.com`（429）、`ghproxy.net`（慢），最终 `github.fxxk.dedyn.io` 与 `gh.jsdelivr.fyi` 达 4.7–5.5 MB/s。

**动作**：写多线程 Range 分段下载器，8 MB 分段、24 线程、失败自动换镜像。

**结论**：跨境大文件下载的瓶颈在单连接质量，分段并发 + 多镜像兜底是唯一可行解。

## 阶段四：解包（关键洞察）

**观察**：5 个分卷解出来是三卷 7z，全量解压 9.09 GB，而当时根盘只剩 6.1 G。

**判断**：不能全量解压。

**动作**：
1. `cat part000 part001 | tar -xz` 流式解 gzip 分卷（不落中间文件）
2. 只解 `*/Content/Paks/*` 一个子集
3. 解完立即 `truncate -s 0` 原始 7z 卷释放空间

**结论**：**先算容量再决定解压范围**，而不是解完再想。流式管道能把峰值压到只剩目标文件大小。

## 阶段五：retoc 尝试与放弃

**观察**：`retoc info` 显示 `compression_methods: [Oodle]`，缺 Oodle 库时 retoc 卡在 socket 等待。

**动作**：从 `WorkingRobot/OodleUE` 取 `liboo2corelinux64.so.9`，按 retoc 字符串里的 SHA256 校验一致后放进同目录。

**结果**：`to-legacy` 跑通但 `Extracted 856 (5142 failed)` + `Failed to find decompression method for shader`，产出几乎全是材质/特效，**没有人物骨骼网格与动画**。

**判断**：retoc 0.1.5 属于"路径还原工具"，不是完整资产提取器；UE5EA 的 shader 与 bulk data 解压能力不足。继续调参收益低。

**结论**：换主引擎，走 CUE4Parse。这里多花了约 3 小时，但确认了边界——不做这一步，后续永远怀疑"是不是 retoc 没调对"。

## 阶段六：CI 化（重要转折）

**观察**：本地 .NET 环境装不上（`dotnet-install` 到 `/tmp` 成功过，但 `/tmp` 被清理后消失），且 CUE4Parse 编译需要完整 SDK。

**判断**：本地不可复现 ⇒ 把提取搬到 GitHub Actions，产物用 Release 带回。

**动作**：写 `.github/workflows/emilia-extract.yml`：取容器 → 建 exporter → 运行 → 打包 → 发 Release → 存 artifact。

**结论**：**用 CI 当执行器**是本次最关键的结构性决策。本地只负责调度、下载、校验与二次分发，重活交给干净环境。

## 阶段七：导出格式的两次纠错

**观察 run 6**：`[mesh] queued=247 total=247 ok=0 fail=247`，全量 `NullReferenceException`。同时只有 `[anim] ok=124 fail=12`。

**判断**：模型用 `Gltf2` 导出器在 UE5EA 骨骼数据上空引用，说明该转换路径对本次资产不成立；动画侧 ActorX 路径基本可用。

**动作**：把 mesh 格式从 `Gltf2` 改为 `ActorX`（`.pskx`），失败栈打印从 4 行加到 12 行。

**结果 run 7**：`ok=113` 模型全部导出。

**结论**：**格式选择比参数调优更关键**。同一份容器，换导出器就从不合格变全通过。动画与模型都选 ActorX 还有一个附带好处：`.pskx` 保留原始骨骼，`.psa` 能直接挂上，不需要重定向。

## 阶段八：上传路径的连锁问题

**观察 1**：AtomGit `POST /releases/{id}/attach_files` 404。

**判断**：AtomGit 不是 GitHub 兼容协议，是 v5（Gitee 风格）。

**动作**：改用 `GET /releases/{tag}/upload_url?file_name=...` 拿预签名 URL 与 headers，再 PUT。

**观察 2**：脚本化 PUT 全部 `http=000`，但手工同参数 PUT 返回 200。

**判断**：不是网络问题，是脚本构建 headers 时的差异（预签名 header 必须逐字带回，含 `x-obs-callback` 中的 base64）。

**动作**：重写上传脚本，headers 原样透传，加 `-w %{http_code}` + stderr 捕获。

**结果**：单文件立即 200 成功。

**观察 3**：连续上传到第 82 个后，`upload_url` 持续 `429 TOO_MANY_REQUESTS`，等待 25 分钟仍未恢复。

**判断**：账号级上传配额，不是速率问题（2s 间隔 = 30/min 也照样被封，说明窗口更长、额度约 80–100 次）。

**动作**：**放弃逐文件**，改为 2 个全量分卷（`emilia-anim.tar.gz.partaa` 25.4 MB、`emilia-mesh.tar.gz.partaa` 199 KB）+ manifest + SHA256SUMS，共 4 次上传，一次通过。

**结论**：面对不确定的平台配额，**用更少、更大的对象打包**是稳健解；逐文件只当"额外便利"，不能当主交付形态。

## 阶段九：校验原则

**判断**：文件名对不代表内容对。

**动作**：
- GitHub 侧比对 API `size` + `digest`
- AtomGit 侧实际下载分卷重算 sha256（`6614c7c7...`，与本地一致）
- 逐文件清单 `ANIM_MESH_MANIFEST.tsv` 记录 path/size/sha256，三处哈希同源

**结论**：跨平台发布必须做**双端独立校验**，不能只信上传返回值。

## 阶段十：配额与"6T 空间怎么用"

**观察**：家目录 20T 挂载、6.3T 可用，但写 35 KB 文件报 `Disk quota exceeded`；紧接着 `dd` 4 GiB 成功，再写小文件又偶尔失败。

**判断**：CFS 目录配额有**延迟回收**特性——刚删/刚占的额度不会立刻回账，短时间内的密集写会撞到瞬时上限。

**动作**：
- 大文件中间态继续放 `/tmp`（overlay，40G）
- CFS 用于长期留存、打包、以及需要持久化的产物
- 写产物前先清理历史 temp 大件（`conv_*/temp` 下 4.7G + 3.3G 等），因为回收站与工作区共享同一配额——用 `delete` 移入回收站并不释放额度，必须真正删除

**结论**：6T 不是"随便写"的许可，而是"存得下、写得紧"；把高频写放 overlay、把存储放 CFS，才是这台机器的正确用法。
