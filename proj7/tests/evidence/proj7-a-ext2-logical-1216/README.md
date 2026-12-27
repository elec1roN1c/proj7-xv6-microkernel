# A · 2026-12-16 ext2 逻辑读验收

**受测候选 [3a03e5c](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/3a03e5c4bbc69fefb30bf24ce5e83c5d2790ef9a)** 包含 A 的共享头 `d34b18f`、发送端 `6c152c9` 与 B 的草稿 [#23](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/23) `9f712b8`。候选独立于主线。默认编译选项，开发镜像 `proj7-xv6-dev:baseline`，不使用临时发送端。

[原始归档](sender.tar.gz) · [A 的命令和判据](../../ext2_read_contract/README.md)

| 验收 | RISC-V | LoongArch |
| --- | --- | --- |
| A 的初版回复与换代（`0260a02`） | 10/10，2 次换代，12 个不同 token | 10/10，2 次换代，12 个不同 token |
| A 增补后完整复跑 | 11 项普通读、1 项 ELF 通过 | 11 项普通读、1 项 ELF 通过 |
| 仅比较前三个参数的负对照 | 第 4 例失败 | 第 4 例失败 |
| B 的正式发送端复跑 | 普通与冷启动通过，3 个反例被拒绝 | 普通与冷启动通过，3 个反例被拒绝 |
| 根盘提交前、提交后、ACK 后及排队双写者 | 3 个窗口、14 项通过 | 3 个窗口、14 项通过 |
| ext2 和 FAT32 覆写、块服务交接 | 每卷 4 项，含 ACK 故障的块服务检查通过 | 每卷 4 项，含 ACK 故障的块服务检查通过 |

[增补复跑原始串口](attachment-elf.tar.gz)包含前 10 项和新增两项。第 11 项没有传输附件，服务照常回复，普通读返回 -1，服务不退出。第 12 项的 ELF 头已交付 64 字节，回显设备号错误，首次执行失败，再次执行同一文件输出 ELF_OK。两端各有 13 个不同的普通读注入和重放 token。

初版归档内 `a1-*` 为 A 的串口和版本，`red/only.diff` 是仅用于隔离副本的故意退化，`red/*/serial.txt` 记录拒绝位置。`b-*` 含 B 夹具的分区快照、哈希和串口，`b.txt` 为两端复跑输出。`check-*/all.txt` 是按[集成入口](../../integration/run.py)分别执行根盘三窗口、排队写者、双卷覆写和块交接的输出，不计作完整三方集成，也不计入 B 的 120 轮恢复实验。

在包含 B 测试脚本的联调分支，按下列命令复验选块和重放。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
for arch in riscv loongarch; do
  python3 tests/ext2_user_map/run.py "$arch" 3a03e5c "$out/$arch"
  python3 tests/ext2_user_map/test_trace.py "$out/$arch"
  (cd "$out/$arch" && sha256sum -c ext2.sha256)
done
```

## 默认配置完整回归

[双端完整日志和二次检出证据](verify.tar.gz) · [A 的草稿 #26](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/26) · [C 的补充反馈](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/25#issuecomment-7769727593)

从 `3a03e5c` 干净导出后在开发容器执行 `make verify-all`，退出码 0，最后一行 `verify-all: ALL GREEN`。不含下方任何诊断差异。基础 22/22，含已打开后删除、重挂载和持久化。块服务和控制台在两端分别通过。RISC-V、LoongArch 的完整 `usertests` 各 69/69，三核，未用 `-q`，两端均有 69 个不同测试名和最终通过行，含 6 个慢测。总入口不包含 C 的新路线判定器。

从 `33752ba` 再次干净检出，`src` 树和 `3a03e5c` 同为 `8a22554e5eff830ecf2ec16db2d5be2c1c708df9`。在该检出运行 `python3 tests/backend_route/test_create_exits.py`，原有 3 项历史回放测试通过。用该检出的 HEAD 分别复跑 A 的 12 项、B 的正式普通读与冷读及 3 类反例，均通过。没有用旧回放代替 v1 换代验收。

解包后在归档根目录运行 `sha256sum -c gate.sha256`。`verify.txt` 是总入口输出，`full/tests` 下为双端的服务和完整用户测试原始日志。`versions.txt` 依次为复跑版本、最初受测版本和对应生产源码树。`confirm.txt` 与 `repeat` 是二次检出的命令、串口和停机分区。

## 与 C 的 PR #25 联调

[双端串口、停机分区和诊断差异](integration.tar.gz) · [原始 #25](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/4258d63d033037945f24d8837f6dc84f6ebf2ef4)

**原版 #25 尚未通过。** `orig-*` 保留原测试直接运行的输出。两端均先通过普通冷读，随后在覆写阶段把合法的写映射行算进三行收据，报 `ext2 overwrite lacks matched token, receipt and target write`。`exec_route` 在 `/mnt/go` 已输出 COLD 时误拒绝 op 4。再用原版 `check_create_exits` 单独回放诊断运行中实际取得的换代串口，两端均误拒绝新服务的读请求，见 `exit-replay.txt`。原版整套测试在覆写处已停止。

**A 的隔离诊断通过，仍需 C 独立交付。** `diag-*` 使用同一生产提交，基于 #25 仅在测试副本应用 `temporary.patch`。限定本组短文件必须走 v1，保留写映射并按盘面逐项校验，核对首次写入、重开文件和换代后服务，捕获 ELF token，停机取样后再冷启动。两个架构均完整跑通 `--ack --two-writers`。差异仅适用于本次固定夹具，不能代替 #25 的历史模式、负例、范围外检查或独立复核。没有改 C 分支。

| 实测事件 | RISC-V | LoongArch |
| --- | --- | --- |
| 普通 ext2 冷读 | inode 15 → 块 164，9 → 6 → 5，8 字节，EOF 无 I/O | 同左 |
| 创建及首写各两次换代后 | 新服务 14，inode 15，首写集合含块 164 | 同左 |
| `/mnt/go` 冷装载 | 7 片，2993 字节，块 164、168–170 | 9 片，5212 字节，块 164、168–172 |
| 同一程序段读取换代 | 14 → 16，重放去重后 7 片，0 次冷块完成 | 14 → 16，去重后 9 片，0 次冷块完成 |

各行来自不同启动或夹具，PID、inode 和块号仅描述本次记录。ELF 换代为热读，不能据此宣称发生了设备访问。这里的块号是卷内编号。重放见 `exec/kernel-exec.log`。

在含联调提交和 #25 对象的干净联调副本，用开发镜像执行。先将归档解到空目录并设为 `E`（绝对路径）。以下只覆盖临时导出的测试文件。

```sh
set -eu
(cd "$E" && sha256sum -c snapshots.sha256)
work=$(mktemp -d)
git clone --local . "$work/diag"
git archive 4258d63 tests/backend_route tests/service tests/exec_route tests/ext2_overwrite | tar -x -C "$work/diag"
cd "$work/diag"
git apply "$E/temporary.patch"
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" 3a03e5c "$work/$arch" --ack --two-writers
done
```

## 生产代码增量与职责

固定 `41290d3` 北航原版、`2d5310e` 上轮主线和 `3a03e5c` 联调代码。`git diff --numstat 41290d3 3a03e5c -- src` 按文件归类，包含注释、空行与移植。总数不等于原创量，也不能据此推断个人贡献。

| 相对北航的范围 | 文件 | 增加 | 删除 |
| --- | ---: | ---: | ---: |
| `src/kernel`，含两架构和服务镜像入口 | 43 | 3445 | 97 |
| `src/user` 五个服务映像的 C 源和 `service.ld` | 6 | 920 | 0 |
| `printf.c`、`user.h`、`usys.pl` | 3 | 102 | 24 |
| 内核、服务及用户接口小计 | 52 | 4467 | 121 |
| `src/Makefile`、`mkfs/mkfat32.c` | 2 | 71 | 7 |
| `src/user` 其余演示与测试程序 | 9 | 1429 | 0 |
| `src` 全部 | 63 | 5967 | 128 |

仅看 `git diff --numstat 2d5310e 3a03e5c -- src`，A 的 `svc.h` +1、`file.c` +8/−4，B 的 `svcfs.c` +72/−3，合计 +81/−7。A 的 `tests/ext2_read_contract` 另有 5 个文件，初版 287 行（`0260a02`），扩至 12 例后共 313 行，不计入上表。没有改写通用 IPC、块缓存或恢复协议。

### 本轮调用链

```text
read → sys_read → fileread ──────────────────┐
exec → kexec → ELF 头 / 程序头 / loadseg ────┴→ read_service_file
  → svc_wait_ready → kipc_call_buf → kipc_guarded → call
  → svcfs 的 ipc_recv → read_ext2_logical → read_data
  → fs_read_block → sys_fs_read_block → bread
    ├─ 命中缓存 → 复制到服务
    └─ 未命中 → hal_disk_rw → block_rpc → transfer → svcblock → 设备完成
  → ipc_data 暂存 → ipc_reply → call 返回 → 检查 PID、op、四参数 → either_copyout

服务退出 → svc_exit → ipcclose 唤醒等待者，旧实例退出查找
  → svcsuper 收到 svc_event → svc_restart → 重置映像、新 PID、svc_ready
  → 原调用在旧 PID 失效时等待就绪，重发未完成片，分配新 token
```

普通读和 ELF 先进入共享 I/O 门再锁 inode。内核保持身份、长度裁剪、分片和交付，服务按盘面解释直接块和一级间接块，空洞补零。返回错误不走旧路径。只有普通读整体成功且返回正数才推进共享偏移，ELF 读取失败则放弃装载。路径查找、目录、写映射、缓存及从 274432 起的读映射留在内核。图中块服务为本次默认配置。

### A 负责范围的可追溯记录

| 工作 | 已能定位的依据 | 人工归属 |
| --- | --- | --- |
| 通用 IPC 与恢复 | `c03dd2e` 分离负载，`2cb697b` 缩小接收扫描范围，`cfa1f88` 验证双收据 | 本轮复用，既往设计与修改比例待核 |
| 普通读和 ELF | 北航提供 VFS、ELF 装载与 ext2 基础。`d5f50c3` 将 ELF 头、程序头和段读取接到服务，`bba654e` 调整读门唤醒 | 本轮沿用，既往个人贡献待核 |
| 总集成与材料 | `900ef81` 排队写者与恢复，`46e9207` 创建、首写和重开验收，`cfa1f88` 答辩材料更新 | 含团队协作，个人讲解和历史来源待核 |
| 本轮逻辑读 | `2d5310e` 接口，`d34b18f`、`6c152c9` 生产改动，`0260a02`、`2ef8a49` 测试，`78cdd91` 联调记录 | A 决定迁移范围、操作码、设备字段、错误语义和独立快照。实现与自动验证由 Codex 完成 |

**来源与复核**　基线提供 VFS、挂载卷和设备等基础实现，现有 IPC、监督、写恢复和缓存沿用上轮主线。A 的五项决策见[接口](../../../docs/proj7-ext2-logical-read.md)，本轮 A 代码、测试、图表与复跑由 Codex 完成，原始指令见 [A 页](../../../docs/team-progress/a.md)。B 的实现和 C 的观察器各自保留原来源记录。历史人工修改比例、A 本人讲解与手动复跑、B 交叉复跑、C 独立判据均待相关人员核实。
