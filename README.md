# Dedsec · proj7 · AI 辅助的 xv6 微内核化重构

**已于 2026 年 12 月 27 日 23:19:48 在希冀归档。** 参赛版本请使用 [正式提交 `844b3ee3`](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/dedsec-20261227-final)，共 1,343 个文件。[归档与校验记录](docs/contest/submission-20261227.md) · [技术报告](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/submit/proj7-final/技术报告.pdf) · [答辩演示](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/submit/proj7-final/答辩演示.pdf) · [双架构验收](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/tests/evidence/proj7-rc3/README.md)

`main` 保留研发过程，以下代码与实验结果对应归档前的开发版本。查看[研发阶段交付材料](submit/proj7-final/README.md)或 [A 的最新进度](docs/team-progress/a.md)。

<p align="center">
  <img src="docs/assets/proj7.webp" width="100%" alt="proj7 · xv6 Microkernel，用户态服务与内核分层示意图">
</p>

<p align="center"><strong>面向 RISC-V 与 LoongArch 的 xv6 微内核化实验</strong><br>
独立用户态服务 · 进程间通信 · 故障恢复</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/proj7-defense/result.html">故障回放</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="#双架构实测">双架构实测</a>
</p>

**可复查的结果**　[双架构 30 组回归与总集成](tests/evidence/proj7-orphan-1226/README.md) · [三版本同机性能](tests/evidence/proj7-perf-geometry-1226/README.md) · [配对提交](tests/evidence/proj7-pair-speed-1225/README.md) · [停滞恢复](tests/evidence/proj7-stall-1225/README.md) · [项目进度](docs/team-progress/a.md)

**[观看演示视频 · 百度网盘](https://pan.baidu.com/s/1ah9EwgZ-B0Rz0Q0VNCsouA?pwd=bdpa)**　提取码 `bdpa`　·　13 分 27 秒　·　A 用中文讲解并录制旁白，内嵌中文字幕 · [章节索引](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/docs/contest/video.md)

## 这 4 个字节写进去了吗？

文件里已有 `head`。应用写入 `tail`，文件服务却在回复前退出。新服务接手后，内核用**同一个请求号**查询磁盘上的完成记录，决定 `write` 的返回值。再用共享偏移的另一个描述符写入 `!`，看它落在哪里。

| 服务退出时点 | 返回值 | 偏移 | 重启后读回 |
| :--- | :---: | :---: | :--- |
| 日志提交前 | `-1` | `4` | `head!` |
| 已提交，写入回复丢失 | `4` | `8` | `headtail!` |
| 已确认，确认回复丢失 | `4` | `8` | `headtail!` |

两种架构上，已提交的写入都只推进了一次偏移。本例只验证根盘已有块内的 4 B 写入。另有[对齐追加实验](tests/evidence/proj7-append-1225/README.md)验证根盘一次 4 KiB 追加的确认和重放。ext2、FAT32 与跨多笔事务的写入有各自的恢复边界。

下载 [离线回放](docs/proj7-defense/result.html) 后用浏览器打开，可切换架构和退出时点，逐条查看串口与磁盘记录。下方命令在开发容器中启动两种架构的 QEMU，按 3 个时点分别终止文件服务，用独立解析器核对分区内容并生成这次实跑的回放页。需要一个新的输出目录，录像时选择宿主机可见的挂载路径。

```bash
python3 tests/release/story.py ./demo-output --run
```

打开 `demo-output/result.html`，按 1、2、3 切换故障时点，用左右键逐步查看。该目录还有磁盘快照和串口日志，请勿提交临时镜像。完整实验说明见[集成测试步骤](tests/integration/README.md)。

## 快速开始

**拿到源码 ZIP 时**，解压进入 `proj7/`，用下面相同的 Docker 构建和运行命令，跳过克隆与切换目录两行。容器内运行以下命令。在只读的源码目录也能执行。每次选一个新的输出目录，完整回归与总集成可以分开运行。

```bash
set -eu
d=$(mktemp -d)
bash tests/release/from-export.sh demo "$d/demo"
bash tests/release/from-export.sh incident "$d/incident"
bash tests/release/from-export.sh matrix "$d/check"
bash tests/release/from-export.sh integration "$d/verify"
bash tests/release/from-export.sh model "$d/model"
```

演示会清洁构建两个普通内核，实跑三卷复制、块服务换代、同盘重启和复读。`incident` 在两架构重现第 951 步中断并核查 39 簇回收。除普通演示外，各项先核对压缩包清单，再在临时目录生成一次本地提交供测试脚本导出。用 `VERSION` 中的生产源码树标识核对版本，临时提交号只用于本次复验。无需访问私有仓库。已有克隆可直接运行 `python3 tests/release/demo.py "$(mktemp -d)/demo"`。

**从 GitHub 开发时**，需要 Git、可运行 Linux 容器的 Docker 和仓库读取权限。以下命令使用 Bash。Windows 上建议在 WSL2 Ubuntu 的 `~/src` 下克隆仓库。

```bash
git clone https://github.com/elec1roN1c/proj7-xv6-microkernel.git
cd proj7-xv6-microkernel
docker build -t proj7-xv6-dev:baseline .
docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  --mount "type=bind,source=$(pwd),target=/xv6" \
  --workdir /xv6 proj7-xv6-dev:baseline bash
```

进入容器后，先让块服务读取三个文件系统的超级块，再终止服务，检查新进程能否读回相同内容。

```bash
bash tests/check_env.sh
bash tests/block_svc/run.sh riscv
bash tests/block_svc/run.sh loongarch
```

两次运行都应以 `Result: PASS` 结束。串口记录在 `tests/block_svc/logs/`，可对照 `blkfault: old=` 与 `blkfault: new=` 查看重启前后的进程号。[块服务测试说明](tests/block_svc/README.md)

<details>
<summary><strong>开发环境与手动启动 QEMU</strong></summary>

首次构建前运行 `git --version` 和 `docker version`，确认 Docker 同时显示 Client 和 Server。使用 Docker Desktop 时给 WSL 发行版启用集成。[Dockerfile](Dockerfile) 基于 Ubuntu 24.04，安装两套交叉编译器和 QEMU，预构建内核与镜像。再次开发时在仓库根目录重跑上面的 `docker run` 即可。

在容器内选择一个架构。出现 xv6 shell 后运行 `ls` 或 `usertests -q`，按 `Ctrl+A`，松开后按 `X` 退出。切换架构前清理构建产物。

```bash
make -C src clean && make -C src ARCH=riscv CPUS=1 qemu
make -C src clean && make -C src ARCH=loongarch CPUS=1 qemu
```

</details>

<details>
<summary><strong>日常测试、20 轮故障注入与完整回归</strong></summary>

以下命令在容器的 `/xv6` 下运行。各组可单独选择。同一工作目录内请串行执行，测试会重建共享镜像。需要并行回归时，为每个任务准备独立工作目录。

```bash
# 快速验收与跨文件系统复制
make test_baseline && make run
make loongarch_baseline && make run
make public_vfs && make run
make loongarch_public_vfs && make run

# 服务、IPC 与代理故障。日常自测可将 20 改为 1
bash tests/verify_a.sh riscv 20
bash tests/verify_a.sh loongarch 20

# 启动依赖改动后，验证必需服务先于 shell 就绪
bash tests/service/run.sh riscv gate
bash tests/service/run.sh loongarch gate

# 22 个回归测试点及两套完整 usertests
make verify-all
```

快速验收应出现 `[test_baseline] result: PASS`。完整回归应出现 `run_all: PASS (22/22)`、两个架构各自的 `[full_usertests] …: PASS` 和 `verify-all: ALL GREEN`。构建日志、快测与完整测试串口位于 [tests/test_baseline/logs/](tests/test_baseline/logs/)。用 `git rev-parse HEAD` 记录受测版本。

[单项命令](tests/README.md) · [测试矩阵](tests/MATRIX.md) · [三人总集成](tests/integration/README.md) · [性能复测方法](tests/baseline_compare/README.md)

</details>

## 系统架构

一次普通文件冷读会经过内核代理、用户态文件服务和块服务。内核负责路径切分、挂载表、文件锁和写入授权。文件服务在发布挂载前检查 ext2 与 FAT32 的卷和根目录。应用以 `O_RDONLY` 打开文件时，xv6、ext2 和 FAT32 的普通目录项由文件服务匹配。文件服务按逻辑偏移选择普通文件数据块，并在进程内缓存 16 KiB 逻辑数据。物理块缓存保留在内核。下表从请求经过的代码出发，列出各组件的职责。

| 组件 | 职责 | 深入阅读 |
| :--- | :--- | :--- |
| [根盘请求与收据](src/kernel/fswrite.c) | 保存逻辑请求号，处理 `dup` 和 `fork` 共享的文件偏移 | [IPC 与恢复协议](docs/proj7-a.md) |
| [svcfs](src/user/svcfs.c) | 识别附加卷，匹配路径分量，解析三卷文件和 ELF 映射，选择新对象和数据位置，提出覆写与增长目标，查询根盘收据 | [根盘读取](docs/proj7-b-read.md) · [日志事务](docs/proj7-b-journal.md) |
| [svcblock](src/user/svcblock.c) | 提交和回收 virtio 请求，适配 RISC-V MMIO 与 LoongArch PCI | [在途 I/O 验收](tests/block_svc/README.md) |
| [svcconsole](src/user/svcconsole.c) | 处理普通输出、输入行编辑和回显，重启后继续接收请求 | [控制台发送](docs/proj7-service-lifecycle.md#控制台发送服务) |
| [svcsuper](src/user/svcsuper.c) | 接收服务退出事件，按角色控制重启和退避 | [独立引导与就绪条件](docs/proj7-service-lifecycle.md) |

## 双架构实测

**内存紧张时的 IPC**　预先映射好消息和数据缓冲区，耗尽来宾空闲物理页再同时放行 8 个客户端。旧版 96 个客户端的首次 1 KiB 附件请求均失败。新版复用特权页中的空闲区域，96 个客户端完成了 288 次带附件的调用，包括错误回复时保持输出不变。两架构各测 1、3、8 核。[控制条件、复现实验与代码量](tests/evidence/proj7-ipc-1225/README.md)

**换代时打开的文件是否仍然正确**　[独立文件模型](tests/evidence/proj7-model-1226/README.md)在 1、3、8 核上检查 55,296 步、162 次服务替换和 18 组同盘重启。它复现了删除后的旧描述符污染 FAT32 新文件的历史错误，并帮助定位了[龙架构高编号核确认中断后超时](tests/evidence/proj7-irq-1226/README.md)。

**调度开销（`4cd1984` 专项）**　[跳过空进程槽](tests/evidence/proj7-slots-1226/README.md)后，同样完成 128 次读回复，单核下进程锁获取次数的中位数减少 74.01% 和 81.16%。另用三核普通内核与修改前的 `2f35705` 比较，双客户端 1 KiB 热读吞吐提高 55.99% 和 20.96%。两种架构各 6 轮均提高。

**块设备容量**　[重启前后读盘](tests/evidence/proj7-orphan-1226/README.md)时，用两种大小的镜像分别查询容量。LoongArch 的旧实现固定返回 0。当前 MMIO 与 PCI 两种接口均读到与实际镜像一致的 143,264 或 143,301 个扇区。

**挂载前的检查**　[把根目录故障注入临时镜像](tests/evidence/proj7-orphan-1226/README.md)。`e841c4d` 允许挂载，本版在两个架构上分别拒绝根 inode 未分配的 ext2 和根簇自环的 FAT32。故障构建另测 60 次错误回复均能还原原目录，12 次服务退出后原调用完成重试。该检查只覆盖卷入口条件。[挂载开销](tests/evidence/proj7-mount-time-1226/README.md)单独记录。

**服务内数据缓存**　[三卷覆写与换代](tests/evidence/proj7-orphan-1226/README.md)先读入 2 KiB 数据，再分两次重读。xv6、ext2、FAT32 分别保留 2、2、4 次服务回复，向内核取块从 4、8、11 次降到零。代价是每个文件服务增加四页，写入前清空全部有效位。[工作集从 8 KiB 增至 32 KiB](tests/evidence/proj7-geometry-window-1226/README.md)后，本版与缓存前版本的吞吐接近，增幅降至 0.2% 以内。

**FAT32 删除后中断**　[在两个架构重建同一事故](tests/evidence/proj7-orphan-1226/README.md)。旧版重启后留下 39 个失去引用的簇。项目标记卷现在由文件服务检查归属，内核逐簇回收。每架构另测 75 个设备写入后的重启点。删除并关闭一个 8 簇文件的设备写入从 19 次增至 28 次。旧卷保留原行为，未验证扇区撕裂。

两架构默认配置均已验证的源码版本为 `743c41b`。每架构含 11 组基线、3 组服务测试和完整的 69 项 MIT usertests。额外的故障实验覆盖块服务退出、服务连续接替、共享偏移、真实满盘和编号耗尽。[完整记录和实跑命令](tests/evidence/proj7-orphan-1226/README.md)

无需等待 QEMU 即可在开发容器中解包复核。以下命令核对 3,325 份文件，重建请求和分区变化，也会复核 6 次停机、装载段大小和 1、3、8 核服务停滞与内存耗尽实验。两架构分别执行。压缩归档解开后需要最多约 3 GiB 临时空间。

```bash
set -eu
p=tests/evidence/proj7-orphan-1226/dual.tar.xz
echo "2cb4574da1a07053475db3a4e9be1801b1fe04422cd61bbaf7170c04f601d0ef  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
bash tests/release/replay.sh "$d"
python3 tests/release/story.py "$d" --check
```

[三版本同机复测](tests/evidence/proj7-perf-geometry-1226/README.md)保留容量修正版 `f38e7a3` 的结果，未计入新增的 FAT32 回收逻辑。每个负载按六轮配对吞吐比值取中位数。下表与北航原版比较。目录行合并三卷各六对样本，限于反复访问的热路径。

| 负载 | RISC-V | LoongArch |
|---|---:|---:|
| 深度 6 路径打开，双客户端 | +690.0% | +369.8% |
| 根盘 4 KiB 分次写入 128 KiB | +130.23% | +56.70% |
| 根盘 512 B 分次写入 128 KiB | +36.21% | −10.32% |
| 根盘 1 KiB 热读，双客户端 | +72.17% | +8.86% |
| 根盘 4 B 覆写，双客户端 | +35.12% | −50.72% |

4 KiB 按页追加把设备写请求从北航的 756 次降到 431 次。LoongArch 两个进程各自覆写小记录时，默认收据逐笔确认，同一批有 1,536 次设备写，北航的中位数为 770 次。[逐块追加与按页追加对照](tests/evidence/proj7-append-perf-1225/README.md)另列历史数据。

[同机双客户端实验](tests/evidence/proj7-pair-speed-1225/README.md)使用 `b1e33ef` 的可选配置。配对整块确认相比同版本默认单槽，双客户端 4 B 覆写吞吐的逐轮比值中位数在 RISC-V 提高 39.0%，LoongArch 提高 44.2%。LoongArch 依然低于北航原版 35.3%。[核对双槽实验及跨重启边界](tests/evidence/proj7-paired-1225/README.md)

<details>
<summary>12 月 13 至 15 日早期基线结果</summary>

2026 年 12 月 13 日的集成验收使用三核 QEMU。下表对应源码树 `a28d23e`，每一项都能追溯到当次记录。[完整结果与串口归档](tests/evidence/proj7-a-integration-1213/README.md)

| 验收项 | RISC-V | LoongArch |
| :--- | :---: | :---: |
| 基线与挂载 | 11 / 11 | 11 / 11 |
| 完整 `usertests` | 69 / 69 | 69 / 69 |
| 块服务在途读写故障 | 8 / 8 | 8 / 8 |
| 代理故障重复测试 | 20 / 20 | 20 / 20 |
| [ELF 冷启动与服务换代](tests/exec_route/README.md) | [7 条记录](tests/evidence/proj7-a-integration-1213/riscv-exec.csv) | [7 条记录](tests/evidence/proj7-a-integration-1213/loongarch-exec.csv) |
| 普通文件请求路径 | [42 条记录](tests/evidence/proj7-a-integration-1213/riscv-files.csv) | [42 条记录](tests/evidence/proj7-a-integration-1213/loongarch-files.csv) |

**12 月 15 日更新**　[12 月 14 日验收](tests/evidence/proj7-a-integration-1214/README.md)已补齐早期缺失的 7 项接收记录，并通过控制台阻塞输入换代测试。[#22](tests/evidence/proj7-a-pr22-1215/README.md) 将三卷创建、首写、覆写共 9 项的接收与写入记录，以及创建和首写期间的服务换代纳入强制检查。关闭和重开等阶段仍由内核处理。

**性能代价**　与北航基线同机、等缓存比较，当时的实测版本在 84 组配对中吞吐均低于基线。单客户端覆写 4 字节时，RISC-V 的吞吐中位数从每秒 242.8 笔降至 136.3 笔，LoongArch 从 252.6 笔降至 129.9 笔。[原始样本与分析](tests/evidence/proj7-buaa-compare/README.md) · [离线图表](docs/proj7-defense/performance.html)

</details>

## 项目与团队

2026 年全国大学生计算机系统能力大赛 · 操作系统设计赛 · 中西部与华南区域赛 · 功能挑战赛道。赛题为 **AI 辅助的 xv6 微内核化重构**。

[实施方案](docs/proj7-plan.md) · [答辩演示与问答](docs/proj7-defense/README.md) · [早期集成记录](docs/proj7-integration.md) · [写者排队与共享偏移](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/98c9cb380c5b890f3a59b455ae36e346e3af717c/tests/evidence/proj7-a-fifo-recheck/README.md)

<details>
<summary><strong>队员进度与协作</strong></summary>

[A · 内核、IPC 与联调](docs/team-progress/a.md) · [B · 文件系统与恢复](docs/team-progress/b.md) · [C · 驱动与验证](docs/team-progress/c.md)

每人在 `main` 维护自己的进度页，页首列出当前工作和下一项验收目标。验收通过、接口变更或需要协作时，补充带日期的记录、对应提交或测试日志，以及需要谁配合。

</details>

本项目基于北航 HandsoMeOS [`41290d3`](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/commit/41290d31543e3e092c146d0bfd266f3ea16b30ce)，双架构与三种文件系统由基线提供。开发代码在 [src/kernel](src/kernel/) 和 [src/user](src/user/)，本项目材料在 [submit/proj7-final](submit/proj7-final/)。完整克隆保留原提交历史、[MIT 参考副本](https://github.com/mit-pdos/xv6-riscv/tree/7d7adbb1b0acbd67c9766a20d0f9900fef2789fa)和基线历史演示。交付包排除了副本与基线演示。

[北航原 README](README.buaa.md) · [原始设计](docs/design.md) · [许可证与来源](docs/contest/compliance.md) · [基线许可证](LICENSE) · [MIT xv6 许可证](src/LICENSE)
