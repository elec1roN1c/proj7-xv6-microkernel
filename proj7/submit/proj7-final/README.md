# proj7 交付入口

[打开离线评审页](index.html) · [录像与答辩手册](guide.html) · [要求与验证索引](../../docs/contest/评审核对.md)

**AI 辅助的 xv6 微内核化重构**　2026 操作系统设计赛 · 中西部与华南区域赛 · 功能挑战赛道

| 用途 | 入口 |
|---|---|
| 先看运行结果 | [故障回放](../../docs/proj7-defense/result.html) · [普通内核与双架构实跑](../../README.md#快速开始) |
| 阅读设计与对照 | [技术报告 PDF](技术报告.pdf) · [带源码链接的正文](../../docs/contest/proj7-final-report.md) |
| 答辩和录像 | [演示网页](答辩演示.html) · [演示 PDF](答辩演示.pdf) · [逐镜头脚本](../../docs/contest/proj7-recording-script.md) · [现场问答](../../docs/proj7-defense/qa-final.md) |
| 复核测试与性能 | [双架构统一验收、文件模型与恢复](../../tests/evidence/proj7-acceptance-1226/README.md) · [早期文件模型反例](../../tests/evidence/proj7-model-1226/README.md) · [三版本同机性能](../../tests/evidence/proj7-perf-current-1226/README.md) · [4 B 分阶段证据](../../tests/evidence/proj7-perf-current-1226/phases.csv) |
| 核对修改范围 | [源码差异](source.diff) · [第三方来源及许可证](../../docs/contest/compliance.md) · [AI 使用说明](../../docs/contest/ai_usage.md) · [关键提示词](../../docs/contest/proj7-prompts.md) |

下载或解压后直接用浏览器打开 HTML，无需服务器。演示页用左右键翻页，按 N 打开或隐藏讲稿，按 F 切换全屏。网页地址末尾加 `#5` 可跳到指定页。故障回放用 1、2、3 选择退出时点，点击步骤或用左右键推进。演示讲稿只在网页中显示。技术报告的内部引用指向文末路径表，可对照工程目录离线查阅。Markdown 正文提供可直接浏览的相对链接。

## 核对版本

双架构统一验收、文件模型、故障恢复、目录扩容、提案测试与本轮性能实验共同使用 `5795bdfdc6c0e1e5f87145f52e3d8780ea09ada9`，生产树为 `9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd`。默认构建使用单收据槽，双槽和配对提交为独立实验。历史记录各自标明版本。

本副本沿用原始导出 `662491a` 的生产代码和原始记录，修订交付材料与级联故障测试的暂停方式。在项目根目录查看 [VERSION](../../VERSION)。`revision` 指生成本次工程包的提交，文档与页面以本包 [SHA256SUMS](../../SHA256SUMS) 为准。`acceptance` 指实跑的提交，两者的 `source-tree` 必须一致。先在开发容器中核对清单，再从包内源码复跑。

```sh
set -eu
cat VERSION
d=$(mktemp -d)
bash tests/release/verify_delivery.sh "$d/verify"
bash tests/release/from-export.sh demo "$d/demo"
bash tests/release/from-export.sh incident "$d/incident"
```

第一条脚本检查 ZIP 清单、统一验收与性能归档，回放两架构的故障窗口，重新计算每张数据表。看到 `Delivery PASS` 后核对两串标识与 `VERSION` 一致。后两条脚本会从包内源码构建来宾，实跑三卷演示和 FAT32 故障。请预留至少 4 GiB 临时空间。

[.gitignore](../../.gitignore) 逐项保留 10 份 ext2 原始验收日志，其他运行日志仍留在本地。[.gitattributes](../../.gitattributes) 默认保留原始字节，脚本使用 LF 换行。北航文件 `src/user/test1.c` 保留了混合换行，Git 自动转换会改变重建的源码树。打包或导入时须保留这个隐藏文件和原始字节，无需更改全局 Git 配置。

在 Windows 盘中解压后，WSL 可能把普通文件列为可执行。[源码核对脚本](../../tests/release/check_export.sh)只在新建的索引中按本版 `src/` 的普通文件模式复原目录树，保留原文件和全局 Git 设置。离线核验、五个重跑入口和故障回放的 `--run` 都会先检查版本。若出现 `Source tree mismatch`，请核对是否混入其他版本的源码。

运行 `bash tests/release/test_export.sh` 可以在临时副本中复核上述限制。只改执行位应通过。多写一个字节并重算清单后，七个入口都必须拒绝。最后再检查重复的版本字段也会被拒绝。

[从源码重跑回归及总集成](../../README.md#快速开始)不需要访问私有仓库。离线核验旧版实验仅需按相应归档的说明解包。重新构建北航与其他历史版本做性能对照需要保留历史的完整克隆。

## 重新导出与来源

`source.diff` 是相对北航 `41290d3` 的 `src/` 完整差异，含二进制与完整索引。按[独立索引重建](../../docs/contest/compliance.md#核验)检查其结果。交付包只纳入本项目的提交材料目录。完整克隆中，`submit/` 下本目录以外的旧幻灯片与录像均为北航历史材料。

以下仅供保留北航与受测提交历史的开发仓库使用。比赛交付副本无需执行。更新材料并提交后，从项目根目录执行。打包程序只导出给定提交，拒绝覆盖已有输出或引用不匹配的补丁。若生产树变化，需要重新测试并据实更新上述材料。ZIP 文件另存于仓库之外，避免递归打包。

```sh
set -eu
d=$(mktemp -d)
python3 tests/release/package.py HEAD "$d/proj7.zip"
(cd "$d" && sha256sum proj7.zip > proj7.zip.sha256 && sha256sum -c proj7.zip.sha256)
echo "$d"
```

[评审手册](guide.html#tools)已收录 AI 使用说明，工具与模型、人员分工及授权自动执行的范围见该节。演示视频由队员实录，上传后填写根 README 的百度网盘分享地址及所需提取码，再重新导出。贡献与平台最终声明由参赛成员按事实核验。此工程包未替任何成员作出声明，也未代为提交到赛事平台。
