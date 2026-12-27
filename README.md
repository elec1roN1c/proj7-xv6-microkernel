# Dedsec · proj7 队内交接

**RC1 已补入 AI 使用说明，待队员录制视频。尚未向赛方提交。**

正式工程根目录是 [proj7](proj7/README.md)。外层目录用于补齐和复核材料，请单独保管。

[AI 使用说明](proj7/docs/contest/ai_usage.md) · [关键交互](proj7/docs/contest/proj7-prompts.md) · [本次工程快照](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/074762e7fe787b4dda904d8255631beb141b67c2) · [原 RC1 快照](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/ab9571bd3bc103989d6a01b7b82fcb687164f966) · [A 的进度](proj7/docs/team-progress/a.md) · [技术报告](proj7/submit/proj7-final/技术报告.pdf) · [答辩演示](proj7/submit/proj7-final/答辩演示.pdf) · [验收记录](RC1-验收记录.zip)

## 录制视频与重新打包

1. 打开同目录的「交付前先看这里.html」。本机请使用 `proj7-Dedsec-RC1-AI.zip`。若从 GitHub 另取本分支，在干净副本中先执行 `python restore_rc1.py`，再补资料。此命令离线还原含 AI 使用说明的工程 ZIP，并按 SHA-256 检查。无需将约 99 MiB 的压缩包重复存入 Git。
2. 参照[三人录制脚本](proj7/docs/contest/proj7-recording-script.md)完成实录。在 [README](proj7/README.md) 顶部补上本队的百度网盘视频链接及必要的提取码，移除“尚未发布队员实录”。用未登录的浏览器确认链接能打开。视频留在工程外。
3. 在本机双击「材料补齐后重新打包.cmd」，等到出现 `Delivery PASS` 以及打包和复核完成提示。保留带时间的新 ZIP、对应的摘要和本地日志。工具不代填材料，不验证链接真实性，也不会上传或提交。

本机工具使用 Windows Python、Ubuntu-24.04 与导出副本构建的 Docker 镜像。更换电脑时，先在 Windows Python 安装 `markdown-it-py`、`lxml` 和 `reportlab`，保留系统中文字体。在 Ubuntu 的交接目录中运行以下命令构建验收环境。

```sh
docker build -t proj7-xv6-dev:dedsec-1227-rc1-ready ./proj7
```

如只需编译、运行或复核工程，请遵循 [工程说明](proj7/README.md)。若只下载工程分支，可在拥有完整 Git 历史的检出中使用 `tests/release/package.py` 和本次打包输入重建 ZIP。

## RC1 的 AI 说明更新

团队补充了工具、模型和研发分工。七节说明保留了 Codex 参与核心实现及自主迭代的记录，未推定缺失的客户端版本。对应内容见技术报告第 19 节、离线手册、评委问答和录制脚本。视频录好后只需更新项目根 README 的视频段，打包工具允许保留已核对的 AI 说明。

- 以 `e57df0e4ea7bf9edd2bb08e37c217f4dbcc015e6` 为打包输入，生成 VERSION 和 SHA256SUMS 后的工程快照为 `074762e7fe787b4dda904d8255631beb141b67c2`。交接分支的 `proj7/` 与该快照相同。
- [工程包 SHA-256](proj7-Dedsec-RC1-AI.zip.sha256) 为 `8ae6e676affd5ff76cc27f77303c1c9d034e8c3262d463578d098d712adcf39b`。原 RC1 标签 `dedsec-20261227-rc1` 与队内验收包保留，用于追溯下表，不对应新包的文件摘要。
- 与原 RC1 相比，仅 13 份文档或展示文件和 2 份版本及校验文件变化。1,565 个文件均已核对，含 10 份 ext2 日志。1,716 个本地链接含 91 个带定位的链接均通过检查。生产树、测试、原始证据、源码差异和视频占位未变。
- 从本版 ZIP 解压后在断网环境执行交付复核和版本反例检查。RISC-V 与 LoongArch 重新跑通三卷演示、块服务接替、冷启动及写入恢复。性能部分重放已存两批数据，未重新计时或重跑全量矩阵。
- 从干净副本还原的工程 ZIP 与本版逐字节一致。临时副本未填视频时拒绝打包，改动源码或证据时也会拒绝。仅模拟补入视频分享地址后，Windows 打包与离线复核通过。测试地址未收入工程。

## A 的原 RC1 冻结复核记录（2026 年 12 月 27 日）

| 项目 | 复核结果 |
| --- | --- |
| 受测基线 | `5795bdf` 的 145 个生产源码文件，默认单收据槽。生产树 `9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd` |
| 版本对应 | 打包输入 `ebbcb0d5d23f4fbf7f5ec88f1e5a3e8b718e15e9`。加入 VERSION 与 SHA256SUMS 后得到快照 `ab9571bd3bc103989d6a01b7b82fcb687164f966` |
| 交付完整性 | 从空仓纳入 1,565 个文件，10 个 ext2 日志全部入库。逐一模拟遗漏、逐一附加 1 字节，20 个错误全部被拒绝。三种 Windows 换行设置下内容一致，恢复两个脚本的执行位后整棵 Git 树一致 |
| 双架构实跑 | 30/30 组，RISC-V 和 LoongArch 各 69/69 个上游用例。三卷演示、总集成、每端 14 个双写者故障情形和 FAT32 事故复现通过 |
| 模型 | 两种架构、3 个种子、1/3/8 核共 18 组。55,296 步、162 次服务替换，读回 1,248,348 字节 |
| 首次失败与复验 | 初包 `93fb22c` 出现 LoongArch 提前换代。两个架构均可复现。只修正测试中的暂停方式，保护逻辑和超时不变。两端延迟对照通过，随后 40/40 轮级联测试、80 次冷启动、280 份快照一致，2,560 个不一致样本全部被拒绝 |
| 性能 | 重放两批已存样本，每批 252 条根卷样本、108 次重启检查。分别保留 2 次和 1 次进入 shell 前超时。未重新计时 |
| 远端回读 | 从工程分支独立克隆，逐个核对 Git 对象与文件模式，并在断网容器中再次执行交付验证和双架构演示 |

完整记录见 [验收包](RC1-验收记录.zip) 内的 `RC1-checks/README.md`。其中保留首次失败与修复对照，统计不重复累计。所有运行结果来自 QEMU。

原冻结包的摘要见[原 RC1 校验文件](proj7-Dedsec-RC1.zip.sha256)。补齐视频后请改用新生成的带时间戳的 ZIP 和对应摘要。

