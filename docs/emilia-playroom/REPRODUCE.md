# 复现指南

从零开始完整复现本批次提取。适用于任意 UE5EA IoStore 容器。

## 0. 前置

```bash
mkdir -p /tmp/w/{dl,pk,paks}
# 依赖：python3、curl、tar、xz、zstd、7zz（7-Zip 23.01+）
```

## 1. 下载分卷（多镜像 Range 并发）

脚本 `dl.py` 核心逻辑：

```python
MIRRORS = ["https://github.fxxk.dedyn.io/", "https://gh.jsdelivr.fyi/", "https://cors.isteed.cc/"]
BASE = "https://github.com/ytpdre/usmap-dump/releases/download/"
TAGS = ["tg-archive00", "tg-archive2", "tg-archive1"]
CHUNK = 8 * 1024 * 1024      # 8 MB 一段
THREADS = 24
RETRY = 30                   # 单段重试上限，失败后轮换镜像
```

产物：

```
/tmp/w/dl/2854634039_101_6955_.Emilia.s_PLAYROOM_Build_12645272_1_5_.+VR.CV.001.tgz.part000
/tmp/w/dl/2854634039_101_6955_.Emilia.s_PLAYROOM_Build_12645272_1_5_.+VR.CV.001.tgz.part001
/tmp/w/dl/2854634039_105_6955_.Emilia.s_PLAYROOM_Build_12645272_1_5_.+VR.CV.002.tgz.part000
/tmp/w/dl/2854634039_105_6955_.Emilia.s_PLAYROOM_Build_12645272_1_5_.+VR.CV.002.tgz.part001
/tmp/w/dl/2854634039_106_6955_.Emilia.s_PLAYROOM_Build_12645272_1_5_.+VR.CV.003
```

## 2. 流式解 gzip 分卷，拼 7z 三卷

```bash
cd /tmp/w/dl
cat *CV.001.tgz.part000 *CV.001.tgz.part001 | tar -xz -C /tmp/w/pk   # → 第 1 个 7z 卷
cat *CV.002.tgz.part000 *CV.002.tgz.part001 | tar -xz -C /tmp/w/pk   # → 第 2 个 7z 卷
cp *CV.003 /tmp/w/pk/<第3卷名>
cd /tmp/w/pk && mv * 依次为 game.7z.001 game.7z.002 game.7z.003      # 必须按序命名
```

每个卷 3,670,016,000 字节；第三卷 1,428,341,734 字节。

## 3. 只解 Paks（控制磁盘）

```bash
7zz x /tmp/w/pk/game.7z.001 -o/tmp/w/paks -p"https://t.me/HYCF001" "*/Content/Paks/*"
# 解完立即释放源卷
truncate -s 0 /tmp/w/pk/game.7z.00{1,2,3}
```

密码固定 `https://t.me/HYCF001`（无空格）。

## 4. 装 retoc 与 Oodle（可选，仅用于容器诊断）

```bash
# retoc_cli 0.1.5 → /home/marvis/bin/retoc_cli-x86_64-unknown-linux-gnu/retoc
# Oodle 库必须与 retoc 期望哈希一致：
# ed7e98f70be1254a80644efd3ae442ff61f854a2fe9debb0b978b95289884e9c
curl -Lo libliboo2corelinux64.so.9 \
  https://cdn.jsdelivr.net/gh/WorkingRobot/OodleUE@main/Engine/Source/Runtime/OodleDataCompression/Sdks/2.9.10/lib/Linux/liboo2corelinux64.so.9
sha256sum libliboo2corelinux64.so.9   # 必须匹配上面哈希

retoc info  EmiliasPLAYROOM-Windows.utoc    # 看 chunks / packages / compression
retoc list  EmiliasPLAYROOM-Windows.utoc    # 12643 条 chunk hash（无路径）
```

## 5. 主路径：GitHub Actions 导出

`.github/workflows/emilia-extract.yml`（仓库 `ytpdre/usmap-dump`）：

```yaml
env:
  MODE: pc                    # pc | vr
  USMAP: Mappings/MyProject-5.0.0-16433597.usmap
steps:
  - 取 IoStore 容器（.utoc/.ucas/.pak）到 paks/
  - clone ytpdre/CUE4Parse@diag-bindings
  - dotnet build tools/Ue5eaExport（CUE4PARSE_SKIP_NATIVE=1）
  - Ue5eaExport paks/ $USMAP out/
  - tar czf - -C out . | split -b 90m - pkg/emilia-${MODE}-${GITHUB_RUN_NUMBER}.tar.gz.part
  - sha256sum * > SHA256SUMS.txt
  - gh release create / upload
```

本地触发：

```bash
gh workflow run emilia-extract.yml -f mode=pc
gh run list --workflow=emilia-extract.yml --limit 3
gh run view <run-id> --log > r.log
```

导出参数要点：

- 动画格式 `ActorX`（`.psa`）
- 模型格式 **必须** `ActorX`（`.pskx`），用 `Gltf2` 会 100% 空引用
- 目标筛选可传列表，默认 `HARUNA,MOMO,YUI,MIKAN,LAPUN,YAMI`；本批次改为全量

## 6. 下载产物并整理

```bash
# 走镜像下载 CI 打包
curl -L -o p.tar.gz https://gh.jsdelivr.fyi/https://github.com/ytpdre/usmap-dump/releases/download/emilia-export-7/emilia-probe-7.tar.gz.partaa
tar xzf p.tar.gz           # → anim/ mesh/ types.txt run.log

# 生成清单（path / size / sha256）
python3 - <<'PY'
import os,hashlib
...
PY
```

## 7. 二次分发到 AtomGit

```bash
# 1) 建 tag（不要用 GitHub 的 attach_files 路由，404）
# 2) 取预签名地址
curl -H "Authorization: Bearer $ATOMGIT_TOKEN" \
  "https://api.atomgit.com/api/v5/repos/aztcd/motion/releases/<tag>/upload_url?file_name=<name>"
# → 返回 {"url": "...", "headers": {...}}
# 3) PUT，headers 原样带回（含 x-obs-callback）
curl -X PUT --data-binary @<file> -H "<k>: <v>" ... "<url>"
```

**限流**：约 80 次后 429，恢复 ≥20 分钟。批量交付请用分卷，单次上传对象控制在 10 个以内。

## 8. 校验

```bash
sha256sum -c SHA256SUMS.txt
cat part* | tar tzf - | wc -l          # 与 manifest 条目数对齐
```

## 9. 磁盘与配额注意事项

| 位置 | 容量 | 用途 |
|---|---|---|
| `/tmp`（overlay） | 40G，实际可用约 8–20G | 下载、解包、分卷等高频写中间态 |
| `/home/marvis`（CFS） | 挂载 20T / 6.3T 可用，但受目录配额 | 持久化工具（gh、retoc、Oodle）与最终小产物 |

- 不要在 home 做 >1 GB 的中间文件，否则触发 `Disk quota exceeded`
- 配额有延迟回收，刚删完立刻写仍可能报错，等 1–2 分钟再试
- `/tmp` 会被环境回收，工具与产物务必放 home 或已上传的 Release

## 10. 凭据

所有脚本从 `cred.env` 读取（`ATOMGIT_TOKEN=` / `GITHUB_TOKEN=`），**不写入命令行、不打印**。若曾在对话或日志中出现明文，务必吊销重签。
