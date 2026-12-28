# proj7 交付入口

> **正式提交已归档。** [查看 RC3 定稿](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/dedsec-20261227-final) · [视频章节](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/docs/contest/video.md) · [复核记录](../../docs/contest/submission-20261227.md)。本页下方保留归档前的研发资料。

**AI 辅助的 xv6 微内核化重构**　2026 操作系统设计赛 · 中西部与华南区域赛 · 功能挑战赛道

| 用途 | 入口 |
|---|---|
| 先看运行结果 | [故障回放](../../docs/proj7-defense/result.html) · [普通内核与双架构实跑](../../README.md#快速开始) |
| 阅读设计与对照 | [技术报告 PDF](技术报告.pdf) · [带源码链接的正文](../../docs/contest/proj7-final-report.md) |
| 答辩和录像 | [演示网页](答辩演示.html) · [演示 PDF](答辩演示.pdf) · [逐镜头脚本](../../docs/contest/proj7-recording-script.md) · [现场问答](../../docs/proj7-defense/qa-final.md) |
| 复核测试与性能 | [双架构主验收](../../tests/evidence/proj7-orphan-1226/README.md) · [文件模型与故障对照](../../tests/evidence/proj7-model-1226/README.md) · [性能与原始记录](../../tests/evidence/proj7-perf-geometry-1226/README.md) |
| 核对修改范围 | [源码差异](source.diff) · [第三方来源及许可证](../../docs/contest/compliance.md) · [AI 参与说明](../../docs/contest/ai_usage.md) · [关键提示词](../../docs/contest/proj7-prompts.md) |

下载或解压后直接用浏览器打开 HTML，无需服务器。演示页用左右键翻页，按 N 打开或隐藏讲稿，按 F 切换全屏。网页地址末尾加 `#5` 可跳到指定页。故障回放用 1、2、3 选择退出时点，点击步骤或用左右键推进。演示讲稿只在网页中显示。PDF 中的在线源码链接要求仓库访问权限，离线阅读时从同包 Markdown 跳转。

## 核对版本

主验收、故障回放和 FAT32 回收开销对应 `743c41b`。三版吞吐对照保留容量修正版 `f38e7a3` 的同机测量。生产树为 `2f63786aa6322a4782ed1db3e44ccca97bb65dce`，其他历史和实验配置分别注明。无 Git 历史的交付包在根目录包含 `VERSION` 与 `SHA256SUMS`。在开发容器中执行以下命令。请在解压后的 `proj7/` 根目录运行。

```sh
set -eu
cat VERSION
sha256sum --quiet -c SHA256SUMS
d=$(mktemp -d)
bash tests/release/from-export.sh demo "$d/demo"
bash tests/release/from-export.sh incident "$d/incident"
```

[从源码重跑回归及总集成](../../README.md#快速开始)不需要访问私有仓库。离线核验旧版实验仅需按相应归档的说明解包。重新构建北航与其他历史版本做性能对照需要保留历史的完整克隆。

## 重新导出与来源

`source.diff` 是相对北航 `41290d3` 的 `src/` 完整差异，含二进制与完整索引。按[独立索引重建](../../docs/contest/compliance.md#核验)检查其结果。交付包只纳入本项目的提交材料目录。完整克隆中，`submit/` 下本目录以外的旧幻灯片与录像均为北航历史材料。

在完整克隆中更新材料并提交后，从项目根目录执行。打包程序只导出给定提交，拒绝覆盖已有输出或引用不匹配的补丁。若生产树变化，需要重新测试并据实更新上述材料。ZIP 文件另存于仓库之外，避免递归打包。

```sh
set -eu
d=$(mktemp -d)
python3 tests/release/package.py HEAD "$d/proj7.zip"
(cd "$d" && sha256sum proj7.zip > proj7.zip.sha256 && sha256sum -c proj7.zip.sha256)
echo "$d"
```

正式提交和视频链接见[归档记录](../../docs/contest/submission-20261227.md)。上述命令用于复现历史开发包。
