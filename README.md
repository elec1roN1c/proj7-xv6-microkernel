# proj7 · AI 辅助的 xv6 微内核化重构

**Dedsec**　｜　2026 操作系统设计赛 · 中西部与华南区域赛 · 功能挑战赛道

北航版 xv6 的三卷目录查找、文件映射、设备队列和控制台处理由用户进程通过 IPC 协作。内核保留挂载、缓存、日志与最终提交。文件服务在回复前退出后，接替进程怎样判断一笔 4 B 写入该返回成功还是失败？

**[观看演示视频 · 百度网盘](https://pan.baidu.com/s/1ah9EwgZ-B0Rz0Q0VNCsouA?pwd=bdpa)**　提取码 `bdpa`　·　13 分 27 秒　·　A 用中文讲解并录制旁白，内嵌中文字幕

[十章时间索引](docs/contest/video.md#中文) · [离线演示](submit/proj7-final/index.html) · [答辩演示 PDF](submit/proj7-final/答辩演示.pdf)

重点片段　01:38 三卷冷读与块服务接替 · 05:22 回复丢失后如何确认写入 · 10:49 六轮性能对照 · 13:15 复验命令

[English](README.en.md)

## 评审入口

| 复核目标 | 随包材料 |
|---|---|
| 赛题要求、实现范围与限制 | [评审核对表](docs/contest/评审核对.md) · [技术报告 PDF](submit/proj7-final/技术报告.pdf) · [报告原文与源码链接](docs/contest/proj7-final-report.md) |
| 文件系统、IPC 与服务故障 | [三卷查名](docs/contest/rc3-namespace.md) · [短覆写停机与恢复](tests/inline_redo/README.md) · [源码差异](submit/proj7-final/source.diff) |
| 双架构测试及对比 | [本版验收](tests/evidence/proj7-rc3/README.md) · [北航、RC2、RC3 同机实测](tests/evidence/proj7-small-write-rc3/README.md) |
| 研发过程与责任 | [AI 使用说明](docs/contest/ai_usage.md) · [关键提示词与结果](docs/contest/proj7-prompts.md) · [团队贡献依据](docs/contest/human-evidence.md) · [来源与许可证](docs/contest/compliance.md) |

本项目基于[北航 HandsoMeOS](README.buaa.md) 的 2026 年扩展版，使用 C 实现，在 QEMU 的 RISC-V 和 LoongArch 上运行。基线已支持 VFS、HAL、三种文件系统和两种架构。技术报告第 1–5 节说明设计与实现，第 6–15 节记录问题、解决方法与验证，第 16–18 节给出性能和同类项目对比，第 19 节说明研发分工，第 20 节分析 FAT32 故障恢复。

**版本**　RC3 受测提交 `bf3c630`，生产源码树 `75c7416e`。见 [VERSION](VERSION) 与 [SHA256SUMS](SHA256SUMS)。历史证据标明原版本，RC2 的回放和计时单列。所有数据均为模拟器实验。

## RC3 改动与实测

- **三卷查名。** 删除内核的目录查名回调，FAT32 长名解析移入文件服务。创建和硬链接预查不使用缓存。双端各拒绝 21 条错误预查回复，并核对换代后的重试。相对 RC2，内核目录净减 160 行，整个 `src/` 净增 6 行。
- **根卷短覆写。** 对已映射、同一块内且文件不增长的至多 368 B 覆写，默认单槽将收据和重做信息共同发布。无其他事务先提交时，设备写由 6 次减至 3 次。停机实验依赖同一扇区原子写与按序完成。待重放的镜像请先使用 RC3 恢复，旧内核不识别新记录。

[同机六轮](tests/evidence/proj7-small-write-rc3/README.md)每批 256 次根卷 4 B 覆写。表中为每秒写入笔数中位数。变化率先按同轮求比，再取中位数。

| 架构及客户端数 | 北航 | RC2 | RC3 | 相对 RC2 | 相对北航 |
|---|---:|---:|---:|---:|---:|
| LoongArch 单客户端 | 258.17 | 239.56 | 454.98 | +84.62% | +78.33% |
| LoongArch 双客户端 | 492.42 | 248.54 | 492.18 | +100.18% | −0.09% |
| RISC-V 单客户端 | 249.68 | 343.08 | 643.52 | +87.91% | +160.17% |
| RISC-V 双客户端 | 256.47 | 338.04 | 628.28 | +83.47% | +154.42% |

LoongArch 双客户端相对北航由 −49.55% 回到 −0.09%，双方各有三轮更快。对照仅覆盖已有块内短覆写。其他卷、追加和跨块路径未作本轮计时。

## 这 4 个字节写进去了吗？

文件里已有 `head`。应用写入 `tail`，文件服务却在回复前退出。新服务接手后，内核用**同一个请求号**查询磁盘上的完成记录，决定 `write` 的返回值。再用共享偏移的另一个描述符写入 `!`，看它落在哪里。

| 服务退出时点 | 返回值 | 偏移 | 重启后读回 |
| :--- | :---: | :---: | :--- |
| 日志提交前 | `-1` | `4` | `head!` |
| 已提交，写入回复丢失 | `4` | `8` | `headtail!` |
| 已确认，确认回复丢失 | `4` | `8` | `headtail!` |

两种架构上，已提交的写入都只推进了一次偏移。本例只验证根盘已有块内的 4 B 写入。另有[对齐追加实验](tests/evidence/proj7-append-1225/README.md)验证根盘一次 4 KiB 追加的确认和重放。ext2、FAT32 与跨多笔事务的写入有各自的恢复边界。

**如果写入前后都是 `headtail` 呢？** 在偏移 4 覆写相同的 `tail`，两份故障快照读出的内容和长度完全一样。提交前收据为空，`write` 返回 −1，下一笔覆盖偏移 4，得到 `head!ail`。提交后收据匹配，返回 4，下一笔发生在偏移 8，得到 `headtail!`。在[RC2 离线演示](submit/proj7-final/index.html#same)中按 1、2 来回切换。只交换切点快照、保留串口和最终盘，[四个反例](tests/evidence/proj7-same-write-1227/controls.txt)均被拒绝。

下载 [RC2 六组追加回放](docs/proj7-defense/result.html) 后用浏览器打开，可切换架构和退出时点，逐条查看串口与磁盘记录。下方命令在「快速开始」准备的容器中启动两种架构的 QEMU，按 3 个时点分别终止文件服务，用独立解析器核对分区内容并生成这次实跑的回放页。在宿主机挂载的输出目录中查看本次结果。

```bash
python3 tests/release/story.py /out/four-bytes --run
```

打开宿主输出目录中的 `four-bytes/result.html`，按 1、2、3 切换故障时点，用左右键逐步查看。该目录还有磁盘快照和串口日志，请勿提交临时镜像。完整实验说明见[集成测试步骤](tests/integration/README.md)。

## 快速开始

解压和导入 Git 时保留隐藏文件。`.gitattributes` 保留上游源码的原始换行，`.gitignore` 单独保留 [ext2 验收目录](tests/evidence/proj7-c-ext2-route-proof/) 下的 10 份日志。请在含 `Dockerfile`、`VERSION` 和 `SHA256SUMS` 的项目根目录打开 Bash。推荐 Linux 或 Windows 的 WSL2，安装支持 Linux 容器的 Docker。首次构建需要联网，运行时可断网。主机输出目录与项目分开，至少预留 4 GiB 临时空间，镜像和完整回归另计。

**宿主机**　以下命令把工程只读挂载到容器，并把新生成的结果写入独立目录。记录打印出的目录名。

```bash
out=$(mktemp -d "$HOME/proj7-review-XXXXXX")
echo "$out"
docker build -t proj7-xv6-dev:review .
docker run --rm -it --network none --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --mount "type=bind,source=$(pwd),target=/xv6,readonly" \
  --mount "type=bind,source=$out,target=/out" \
  --workdir /xv6 proj7-xv6-dev:review bash
```

**容器内**　先看版本，再选需要的项目。不要并发运行多个模拟器。已有同名结果时使用新的输出目录。

```bash
set -eu
cat VERSION
bash tests/release/verify_delivery.sh /out/verify
bash tests/release/from-export.sh demo /out/demo
python3 tests/release/story.py /out/story --run
bash tests/release/from-export.sh incident /out/incident
```

第一项核验已有归档，应出现 `Delivery PASS` 和两串标识。第二项启动两种普通内核，实跑三卷复制、块服务换代和同盘重启。第三项生成六个退出窗口的回放，回到宿主机打开输出目录内的 `story/result.html`。最后一项在两架构重现第 951 步中断，检查 39 个簇的归属。诊断时保存首次失败日志。

**专项复跑**　上面的离线核验已涵盖同值覆写、原版驱动记录和配对性能的复算。下列第一条会重新编译并核对两端映像。后两条会重新启动 QEMU。原版驱动按固定延时断电，快速磁盘上可能在断电前就写满根卷。本版使用 [QMP 控制器](tests/release/rev5/cut.py)在第一次启动中等到有待安装的已提交事务时暂停虚拟机。原版脚本负责断电、重启与检查，另比较完整根分区。详见[复现实验与范围](tests/evidence/proj7-rc3/README.md)。

```bash
python3 -B tests/release/roles.py
python3 -B tests/integration/same_write.py /out/same --run
python3 -B tests/release/rev5/run.py --run /out/rev5
```

**扩展复跑**　完整回归、三卷总集成与文件模型可分开执行。脚本从清单复制测试输入，在容器临时目录生成本地提交。使用 `VERSION` 中的源码树核对生产版本，无需访问开发仓库。

```bash
bash tests/release/from-export.sh matrix /out/matrix-check
bash tests/release/from-export.sh integration /out/integration-check
bash tests/release/from-export.sh model /out/model-check
```

设备初始镜像由项目构建。完整总集成会保存多组磁盘和快照，请在输出盘另留至少 20 GiB 可用空间。可只运行快速演示和离线复核。各项检查应使用新目录，避免混用不同轮次的输出。

## 复核重点

- **恢复判据**　同时核对文件服务收到的请求、块设备 I/O、应用返回值、共享偏移和重启后的文件内容。参见[集成验证](tests/integration/README.md)。
- **同值覆写**　字节相同时，仅凭文件内容无法判断是否提交。可在[历史回放](submit/proj7-final/index.html#same)中切换两个故障时点，观察 RC2 的收据与偏移。RC3 的内联重做和冷启动证据另见[本版实验](tests/inline_redo/README.md)。
- **原测试与扩展**　[原版 Rev5](tests/evidence/proj7-rev5-1227/README.md)的历史结果、[RC3 复测](tests/evidence/proj7-rc3/rev5/)和[北航两端测试矩阵](tests/MATRIX.md)分别提供，证据中的首次失败也予以保留。

## 验收条件与资料处理

两项恢复专项默认使用 3 个虚拟核，无需绑定宿主 CPU、设置限速或指定临时盘类型。内联重做拒绝测试核对两路串口的完整消息和盘面。Rev5 运行命令会在输出目录保留断电时与重启后的根分区，使用 `python3 -B tests/release/rev5/run.py --check /out/rev5` 可离线重查。历史未命中窗口的记录继续保留。

此提交副本将本机账户路径替换为项目相对路径或中性构建路径，清理了归档中的个人账户字段。两个历史 ext2 镜像内的调试路径按等长替换处理，相关摘要按交付内容重新计算。原始资料保存在队内仓库及独立备份中。

## 源码与许可证

- 内核与 IPC 见 [src/kernel](src/kernel/)，用户态[文件服务](src/user/svcfs.c)、[块服务](src/user/svcblock.c)、[控制台](src/user/svcconsole.c)、[监管进程](src/user/svcsuper.c)分别运行。
- [北航基线与改动说明](src/NOTICE.md) · [项目许可证](LICENSE) · [MIT 许可证](src/LICENSE) · [测试许可](tests/VFS_TESTS_PIN.txt)。技术文档按 CC BY-SA 4.0 许可，原有署名与授权保留。
