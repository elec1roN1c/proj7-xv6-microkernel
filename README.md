# proj7 · AI 辅助的 xv6 微内核化重构

2026 年全国大学生计算机系统能力大赛操作系统设计赛 · 中西部与华南区域赛 · 功能挑战赛道。三人分工、恢复实验及 12 月 27 日前的验收节点见[团队实施方案](docs/proj7-plan.md)。

**本队验收与答辩**　[总集成复跑](tests/integration/README.md) ｜ [双架构实测记录](tests/evidence/proj7-a-integration-1213/README.md) ｜ [三人讲稿、现场演示与问答](docs/proj7-defense/README.md)

**队员进度**　[A · 内核、IPC 与联调](docs/team-progress/a.md) ｜ [B · 文件系统与恢复](docs/team-progress/b.md) ｜ [C · 驱动与验证](docs/team-progress/c.md)

请 B、C 两位队员打开各自的进度页，在页首写下当前正在做的事和下一项验收目标。此后每人在 `main` 维护自己的页，验收通过、接口变更或需要队友配合时，加一条带日期的记录，附上对应的提交或测试日志，并写明下一步和需要谁配合。

本仓库从北航 HandsoMeOS 提交 [`41290d3`](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/commit/41290d31543e3e092c146d0bfd266f3ea16b30ce) 起步，保留该提交及其祖先历史。基线已支持 RISC-V、LoongArch、xv6 文件系统、ext2 和 FAT32。团队将在这个版本上把文件系统与设备驱动移到用户态，验证服务故障后的恢复行为。[北航原 README](README.buaa.md) · [原始设计](docs/design.md) · [许可证与来源](docs/contest/compliance.md)

A 已接入独立服务启动、用户态监管、IPC 附件和文件描述符代理。B、C 的可调用接口与启动样例见[内核与 IPC 验收说明](docs/proj7-a.md)和[服务装载与就绪条件](docs/proj7-service-lifecycle.md)。

B 已在两种 QEMU 架构验证 xv6 根盘数据与完成记录的同事务恢复。复现命令、串口记录和文件服务接入点见[文件系统日志实验](docs/proj7-b-journal.md)。

根盘普通文件的 `read()` 已经由 `svcfs` 解析 xv6 磁盘 inode 和间接块。迁移范围与复现命令见[用户态根盘读取](docs/proj7-b-read.md)。

两种架构从 xv6、ext2 和 FAT32 执行程序时，ELF 头与段数据通过文件服务读取。见[冷启动及服务换代复验](tests/exec_route/README.md)和[写者排队、取消与共享偏移验收](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/98c9cb380c5b890f3a59b455ae36e346e3af717c/tests/evidence/proj7-a-fifo-recheck/README.md)。

普通控制台输出已接入受监管的用户态发送服务。应用仍使用标准 `write`，[控制台发送路径与复验](docs/proj7-service-lifecycle.md#控制台发送服务)记录了重启行为。

A、B、C 合并后的验证结果、复现方法与赛题剩余项见[集成验收记录](docs/proj7-integration.md)。

## 第一次搭建环境

先接受仓库所有者的 GitHub 协作者邀请。以下宿主命令使用 Bash，适用于 Linux 或 Windows 的 WSL2 Ubuntu。Windows 队员建议把仓库克隆到 WSL 的 `~/src` 下，保留 Linux 文件权限，也能加快大量小文件的编译。先安装 Git 和可运行 Linux 容器的 Docker；使用 Docker Desktop 时为该 WSL 发行版开启集成。

```bash
git --version
docker version                  # 应同时显示 Client 与 Server
mkdir -p ~/src
cd ~/src
git clone https://github.com/elec1roN1c/proj7-xv6-microkernel.git
cd proj7-xv6-microkernel
docker build -t proj7-xv6-dev:baseline .
```

[Dockerfile](Dockerfile) 使用 Ubuntu 24.04，并安装两套交叉编译工具链、QEMU、主机编译器和镜像制作工具。首次构建需要下载基础镜像及 Ubuntu 软件包。构建过程会编译内核和磁盘镜像；测例由下一步单独运行。

在**仓库根目录**启动开发容器。下面的绑定挂载让容器直接使用本地源码，测试日志也会保留到宿主机。退出容器后再次运行同一条命令即可继续工作。

```bash
docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  --mount "type=bind,source=$(pwd),target=/xv6" \
  --workdir /xv6 proj7-xv6-dev:baseline bash
```

## 第一次跑通两个架构

以下命令均在容器内的 `/xv6` 执行。每组的第一个 `make` 准备对应架构的内核、测试盘和测试名称，第二个 `make run` 才启动 QEMU 并判定结果。两组依次执行。

```bash
bash tests/check_env.sh             # 末行 environment OK
make test_baseline && make run       # RISC-V，运行 usertests -q
make loongarch_baseline && make run  # LoongArch，运行 usertests -q
```

两次均应看到 `[test_baseline] result: PASS`。如有失败，先查看本次生成的 [tests/test_baseline/logs/](tests/test_baseline/logs/) 下的 `build.log` 和对应架构的 `usertests-quick*.log`。若只想快速验证文件服务相关改动，可单独运行公开的跨文件系统复制测试。

```bash
make public_vfs && make run
make loongarch_public_vfs && make run
```

## 完整回归与日常开发

只验 A 的改动时，在开发容器内依次运行下列命令。每个架构先测服务重启和 IPC，再在同一次 QEMU 启动中执行 20 轮文件代理故障用例。日常快速自测可把 20 改为 1。脚本打印每次运行的独立日志目录。

```bash
bash tests/verify_a.sh riscv 20
bash tests/verify_a.sh loongarch 20
```

改动影响启动依赖时，另跑 `bash tests/service/run.sh riscv gate` 和 `bash tests/service/run.sh loongarch gate`。北航原版的全量回归使用以下入口。

```bash
make verify-all
```

这个入口先检查工具链，再跑 **11 个测试点 × 2 个架构**，最后分别跑两个架构的完整 `usertests`。成功时会依次看到 `run_all: PASS (22/22)`、两个架构各自的 `[full_usertests] …: PASS` 和末行 `verify-all: ALL GREEN`。各测试的日志在 `tests/<测试名>/logs/`，完整 `usertests` 的串口输出在 `tests/test_baseline/logs/usertests-full*.log`。记录本次测试的提交号，可在宿主机执行 `git rev-parse HEAD`。[测试目录和单项命令](tests/README.md) · [测试矩阵](tests/MATRIX.md)

**同一工作目录和容器中串行跑测试。** 准备阶段会重建共用镜像并更新 `.last-test`。完整 `usertests` 脚本会清理其 PID 空间中的 QEMU 进程。并行验证时，每人使用独立克隆或工作树和独立容器。

手动调试时可从仓库根目录执行下列命令，进入 xv6 的 shell 后输入 `ls` 或 `usertests -q`。按 `Ctrl+A`，松开后按 `X` 退出 QEMU。切换架构前先执行 `clean`。

```bash
make -C src clean && make -C src ARCH=riscv CPUS=1 qemu
# 退出上一场 QEMU 后，切换到 LoongArch
make -C src clean && make -C src ARCH=loongarch CPUS=1 qemu
```

主要开发目录是 [src/kernel/](src/kernel/) 和 [src/user/](src/user/)，[xv6-riscv-src/](xv6-riscv-src/) 是上游保留的 MIT 参考副本。[submit/](submit/) 与原有测试证据来自北航基线；团队的新实验按[实施方案](docs/proj7-plan.md)记录对应版本、命令与结果。保留[基线许可证](LICENSE)和 [MIT xv6 许可证](src/LICENSE)。
