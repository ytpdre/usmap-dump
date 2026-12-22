# Emilia's PLAYROOM — UE5EA 资产提取工程文档

本目录记录从 `Emilia's PLAYROOM Build 12645272 (v1.5 + VR, CV)` 分卷包中提取**全部人物动作与人物模型**的完整过程：环境、工具链、命令、失败分析、产物索引与复现脚本。

## 1. 成果速览

| 项目 | 数值 |
|---|---|
| 动画（ActorX .psa） | 124 个 |
| 模型（ActorX .pskx） | 113 个 |
| 解压后总量 | 245.8 MB（257,756,544 字节） |
| 导出成功/尝试 | 动画 124/136，模型 113/113 |
| 源包体积 | 8.76 GB（5 个分卷） |
| 引擎版本 | UE5 EA（`GAME_UE5_0`），Zen / IoStore 容器 |

## 2. 交付位置

| 平台 | 仓库 | Tag | 内容 |
|---|---|---|---|
| GitHub | `ytpdre/usmap-dump` | `emilia-anim-mesh-20261222` | 动画分卷、模型分卷、manifest、SHA256SUMS |
| GitHub | `ytpdre/usmap-dump` | `emilia-export-7` | CI 完整打包（类型清单 + 全部导出文件 + 运行日志） |
| AtomGit | `aztcd/motion` | `emilia-anim-20261222` | 82 个逐文件资产 + 全量分卷 + manifest + SHA256SUMS（共 90 个资产） |

## 3. 快速使用

```bash
# 模型（113 个 .pskx）
curl -LO https://github.com/ytpdre/usmap-dump/releases/download/emilia-anim-mesh-20261222/emilia-mesh.tar.gz.partaa
tar xzf emilia-mesh.tar.gz.partaa     # 得到 mesh/EmiliasPLAYROOM/Content/.../*.pskx

# 动画（124 个 .psa）
curl -LO https://github.com/ytpdre/usmap-dump/releases/download/emilia-anim-mesh-20261222/emilia-anim.tar.gz.partaa
tar xzf emilia-anim.tar.gz.partaa     # 得到 anim/EmiliasPLAYROOM/Content/.../*.psa

# 校验
sha256sum -c SHA256SUMS.txt
```

导入 Blender：安装 `io_scene_psk_psa` 插件，先导入 `.pskx`（骨架 + 网格），再导入同名 `.psa`（动作）。

## 4. 文档索引

| 文档 | 内容 |
|---|---|
| [TECHNICAL-REPORT.md](TECHNICAL-REPORT.md) | 完整技术流程：下载、解包、容器解析、导出、CI 流水线 |
| [THINKING-LOG.md](THINKING-LOG.md) | 决策与思考轨迹：每次尝试的动机、依据与结论 |
| [FAILURE-ANALYSIS.md](FAILURE-ANALYSIS.md) | 12 个动画失败项、retoc 方案的失败根因与后续修复路径 |
| [INVENTORY.md](INVENTORY.md) | 完整文件清单、Release 资产表、历史中间产物清单 |
| [REPRODUCE.md](REPRODUCE.md) | 从零复现的完整命令序列与脚本说明 |

## 5. 已知限定

- 动画与模型为 **ActorX 原始格式**（非 GLB），材质与贴图不在本批次内，需在 Blender/UE 侧重新关联。
- 12 个动画未导出，见 FAILURE-ANALYSIS。
- VR 端 Paks 未纳入本批次，方法可直接复用（同一套工具链，改容器路径即可）。
- 二进制内容按 `.psa`/`.pskx` 原样导出，未做骨骼重定向或动作重采样。

---
生成时间：2026-12-22 | 提取执行环境：TencentOS Server 4.6 / kernel 6.6.119 / overlay 40G + CFS 20T
