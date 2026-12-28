# Dedsec · proj7 正式提交与复核

**2026 年 12 月 27 日 23:19:48（北京时间）**，希冀已归档 [比赛 GitLab 的 `master` 提交](https://gitlab.eduxiji.net/T2026900029913734/project3328599-428716/-/commit/844b3ee325a0ec8deaee4f42372b2659ff725d4e)。官网重新进入「我的报名」后显示「已报名成功」，队伍为 Dedsec，报名证明附件可见。补选保存后，「查看赛题」显示 **proj7 · AI辅助的xv6微内核化重构**，与中西部与华南区域赛功能挑战赛道一致。

[打开正式版](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/dedsec-20261227-final) · [下载 GitHub 快照](https://github.com/elec1roN1c/proj7-xv6-microkernel/archive/refs/tags/dedsec-20261227-final.zip) · [技术报告](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/submit/proj7-final/技术报告.pdf) · [答辩演示](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/submit/proj7-final/答辩演示.pdf) · [视频与章节](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/docs/contest/video.md) · [双架构验收](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/tests/evidence/proj7-rc3/README.md)

## 如何选版本

| 需要核对的内容 | 对应记录 |
|---|---|
| 比赛提交原件 | [`release/dedsec-1227-final`](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/release/dedsec-1227-final) 与标签 [`dedsec-20261227-final`](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/dedsec-20261227-final) 均指向 `844b3ee325a0ec8deaee4f42372b2659ff725d4e` |
| Git 目录树 | `a2c6e79b30092634c1a3ca5de6cf52f04a08de22` |
| 正式版源码树 | `75c7416e722c1193f6523293a06d3a8896fcc0b5` |
| 复验记录 | [VERSION](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/VERSION) 中的 `bf3c630` 标识 RC3 验收提交，`edda1b2` 标识导出修订 |
| 研发过程 | `main` 保留研发代码与队内文档。[A 的进度](../team-progress/a.md) · [RC1 阶段记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/074762e7fe787b4dda904d8255631beb141b67c2/docs/team-progress/a.md) |

比赛 GitLab 分两次写入。第一批 `035b9bfe` 含 1,333 个文件，第二批 `844b3ee3` 增加 9 个测试证据包和根校验清单。希冀下载件的 `HEAD` 指向第二次提交。

## 下载件复核

将定稿 ZIP 的 `proj7/` 与希冀下载件的项目根目录对齐，排除平台生成的 `.git` 元数据。1,343 个文件逐项核对，缺失、多余、内容和执行权限差异均为 0。根清单 1,342 项、测试归档清单 3 项、RC3 证据清单 60 项全部通过。包含技术报告和答辩演示两份 PDF、10 份 ext2 日志。

| 原始文件 | SHA-256 |
|---|---|
| 本地确认的 `proj7-Dedsec-Final.zip` | `eee486253b38a42d85051a14fe88bd5c1a5047cb04c1c5eb730e2cb352b00be4` |
| 希冀下载的 `project3328599-428716.tgz` | `0256a9b5e6f444904a4999815e490bd2567f74da045d9f68e639c2a9f8d4ca3f` |

GitHub 自动生成的 ZIP 使用自己的外层目录和压缩格式。核对时请使用提交号和解压后的 [SHA256SUMS](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/SHA256SUMS)。原始压缩包和报名附件留在本地。

在 Linux 或 WSL 的新目录下执行以下命令，可独立核对正式版，不会切换现有工作区。

```bash
set -eu
git clone --branch dedsec-20261227-final --single-branch https://github.com/elec1roN1c/proj7-xv6-microkernel.git proj7-submitted
cd proj7-submitted
test "$(git rev-parse HEAD)" = "844b3ee325a0ec8deaee4f42372b2659ff725d4e"
test "$(git rev-parse 'HEAD^{tree}')" = "a2c6e79b30092634c1a3ca5de6cf52f04a08de22"
test "$(git ls-files | wc -l)" -eq 1343
sha256sum --quiet -c SHA256SUMS
sha256sum --quiet -c tests/release/archives.sha256
sha256sum --quiet -c tests/evidence/proj7-rc3/manifest.sha256
echo "Verified Dedsec proj7 submission"
```

## 后续复核

- 两份 README 和视频索引均包含网盘链接与提取码。分享文件的外部播放与有效期仍需核实。
- 定稿技术报告 PDF 第 21 页和答辩演示第 18 页写有 Codex，Markdown 报告第 19 节将 RC3 对应工作记为 Claude Code。[AI 使用说明](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/docs/contest/ai_usage.md) 的工具表列了两种工具。请保留原始记录，按实际参与情况说明。同步未改写已交材料。
- 本记录核对的是归档与版本一致性。运行结果以定稿内的实测证据为准，本次同步未重跑 QEMU。
