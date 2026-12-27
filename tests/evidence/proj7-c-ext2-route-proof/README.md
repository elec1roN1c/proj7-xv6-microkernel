# proj7 C · ext2 读路由证明（c-ext2-route-proof）基线

> 12 月 20 日 A 复核补注：第 9 节 a8-map 两份原始 ext2.img 未纳入 Git。请使用 [A 同版本独立复跑的分区与配套记录](../proj7-a-1220/README.md)，不要混用两轮摘要。

2026-12-16 · 分支 `c-ext2-route-proof` · 基线 `46e9207`。
目标见 [初版接口的五项选择](../../../docs/contest/proj7-prompts.md) 与
[成员贡献依据](../../../docs/contest/human-evidence.md)。

**本目录先记录旧版（内核映射 + 操作码 2）的实测。** 新版（操作码 4，服务
选块）需要 A 的共享头文件和发送端提交；截至本文件提交时 `main` 仍只有
操作码 2，A 的 `a-ext2-read-contract` 尚未推送。

## 1. 旧版 ext2 冷读 trace（RISC-V）

候选 `46e9207`，`python3 tests/backend_route/run.py 46e9207 <out> --arch riscv`
的产物在 `baseline-riscv/`。`kernel-route-ext2-cold.txt` 的读取阶段：

```text
route begin read
route fs 6 9 2 164 0 8
route blk 6 5 1 2 164 1
route end 8
```

| 字段 | 值 | 含义 |
|---|---|---|
| 应用 PID | 9 | 普通进程 `vfsroute` 的读取 |
| 文件服务 PID | 6 | `route fs` 的 server |
| 块服务 PID | 5 | `route blk` 的 server |
| 操作码 | `2` | 旧 `SVC_FS_READ_EXT2`，参数为物理块 |
| 目标块 | 164 | 内核在发 IPC 前算出的卷内块号 |
| 偏移/长度 | 0 / 8 | 块内偏移、本片长度 |
| 块完成 | dev 2, block 164, ok=1 | 文件服务发起的成功读取 |

内核映射位置：`src/kernel/file.c` 的 `read_service_file()` 在
`ip->fstype == FS_EXT2` 分支调用 `ext2_file_read_block(ip, offset, &block)`
（`src/kernel/ext2.c` 的 `ext2_file_read_block`/`ext2_bmap`），把算出的
块号放进 `SVC_FS_READ_EXT2` 的 `args[0]` 后才 `kipc_call_buf`。旧版在迁移
范围内一定命中该映射，且冷读恰好两条事件（一条文件请求、一条块完成）。

## 2. 旧版“服务接收后退出”

`run_exit_baseline.py` 只在临时源码副本中注入：内核第一次发 ext2 读时带
`args[3]=1`；`svcfs` 收到后打印标记并退出。内核按旧读循环重试到新代。

命令：`mkdir /mnt; mount ext2 /mnt; cat /mnt/hello.c; echo EXIT_DONE`。
串口 `exit-baseline-riscv/riscv-serial.log` 的关键行：

```text
$ cat /mnt/hello.c
svc: ext2-read-exit: after receive
svc: svcfs: gen ready
#include "kernel/types.h" ...（hello.c 内容完整）
$ echo EXIT_DONE
```

判定：`ext2-read-exit: after receive` 1 次、`svcfs: gen ready` 2 次（初代 +
新代）、`EXIT_DONE` 正常输出。旧版在服务接收后退出时由新代完成同一片，
调用者文件内容正确。测试只改快照，生产源码未变。

复跑：

```sh
python3 tests/evidence/proj7-c-ext2-route-proof/run_exit_baseline.py /tmp/c-ext2-exit --arch riscv
```

## 3. 新旧版判据（先写后验）

| 观测点 | 旧版（`46e9207`） | 新版 v1（待 A/B 落地） |
|---|---|---|
| 内核 `ext2_file_read_block` | 迁移范围内命中 | 迁移范围内 **0 次**（不得预读间接表） |
| 文件服务操作码 | `2 [block, offset, len, 0]` | `4 [inum, offset, len, 2]`（`offset < 274432`） |
| 越界保留片（`offset >= 274432`） | 命中旧映射、`op=2` | 仍命中旧映射、`op=2`（正对照） |
| 服务选块 | 内核给出块号 | 服务从盘面 inode/间接表定位，结果与独立快照一致 |
| 块服务完成 | 来自文件服务、设备与块号匹配 | 同上，目标块与快照一致 |
| 初始化、目录、挂载、写 | 内核 | 不变 |
| 迁移范围旧路径 | 命中 | 若命中即判失败（反例） |

探针与判定器（`tests/backend_route`、`tests/service/check_*_route.py`、
`tests/exec_route`）的兼容改造放在本分支后续提交；旧的 `check_ext2_read_route.py`
当前要求恰好两条事件且 `op==2`，新版需要改成按 PID、设备、目标块和 EOF 判定。

## 4. 旧路径探针（测试构建）

`tests/backend_route/trace.c` 与 `tests/exec_route/trace.c` 增加链接包装
`__wrap_ext2_file_read_block`，每次内核成功映射输出：

```text
route map <caller_pid> <inum> <offset> <block>
```

`route.mk` / `exec.mk` 链接时加 `--wrap=ext2_file_read_block`。现有判定器
按 `route fs`/`route blk` 前缀解析，不受该行影响。

旧版（`HEAD` = `fe061bd` 树）实测 `probe-old-riscv/`：

```text
route map 9 15 0 164
```

应用 9、inode 15、偏移 0、块 164，与旧 `route fs ... 2 164 ...` 一致；
`check_ext2_read_route.py` 仍通过。新版 v1 要求迁移范围（偏移 < 274432）
内该前缀 0 次，越界片仍出现作为正对照。

## 5. LoongArch 基线（同日）

`baseline-loongarch/`、`exit-baseline-loongarch/` 与 RISC-V 同构：

```text
route map 9 15 0 164
route fs 6 9 2 164 0 8
```

`check_ext2_read_route.py` 通过（PID 9 -> 6 -> 5、块 164）；接收后退出用例
`ext2 exit baseline: PASS (loongarch)`。两架构的旧版基线一致。

## 6. 独立复验 B 的 ext2 映射边界测试（预览）

C 在 `origin/b-ext2-user-map`（`9f712b8`）上独立复跑 B 的预览入口，候选
`38f13ca`，双架构：

```sh
for a in riscv loongarch; do
  python3 tests/ext2_user_map/run.py $a 38f13ca /tmp/bmap-$a --preview
  python3 tests/ext2_user_map/test_trace.py /tmp/bmap-$a
done
```

结果：`riscv RUN=0 / TRACE=0`、`loongarch RUN=0 / TRACE=0`，控制台均出现
`PASS: original trace accepted, missing inode/table and wrong data rejected`。
串口与 trace 输出归档在 `bmap-verify-*/`；`ext2.img` 为压缩快照，复核前
`gunzip -k ext2.img.gz` 再运行 `test_trace.py`。

这是 B 的预览（测试发送端 + `--preview`），不是 A 的正式 op 4 发送端；
端到端 v1 验收仍需 A 的共享头文件与发送端提交。

## 7. 按 A 的 PR #25 反馈修订并在联调候选验证

A 的诊断（`tests/evidence/proj7-a-ext2-logical-1216/integration.tar.gz`）指出三处
旧字段假设：覆写阶段把 `route map` 写映射行算进三行收据；ELF 把 op 4 当成
`op==dev` 并误拒块集合；create-exit 的最终读仍按 op 2 检查。修订如下：

- `tests/backend_route/run.py`：ext2 快照改在新启动后保存；`check_create_exits`
  新增磁盘参数，dev==2 时按 v1 校验首写块（盘面解析）、换代后 `route fs ... 4 inode 0 8`、
  `route read` token 与迁移范围内核映射零命中；不传磁盘时保留历史 op 2 路径。
- `tests/exec_route/trace.c` 输出 `elf token`；`run.py` 校验 token 唯一且高位，
  对 ext2 要求 op 4、dev=2，并用快照解析 `/mnt/go` 的块集合与冷启动块完成一致。
- `tests/service/check_overwrite_route.py`：dev==2 严格要求 1 条 v1 读，按快照取
  目标块，并要求覆写阶段首行是合法的 `route map` 写映射；`tests/ext2_overwrite/route.mk`
  为覆盖内核加 `--wrap=ext2_file_read_block`。
- `tests/service/check_create_route.py`：ext2 冷读只接受 `4`。
- `tests/service/check_ext2_read_route.py`：默认只按 v1 判；历史证据需显式
  `--old`。

联调候选 `3a03e5c`（A 发送端 + B `9f712b8`）双架构实跑：

| 项目 | RISC-V | LoongArch |
|---|---|---|
| `backend_route --create-exits` | PASS（ext2 v1 冷读块 164、写映射、8 次换代） | PASS |
| `exec_route` | PASS（inode 15，块 164/168–170） | PASS（块 164/168–172） |
| 历史 `test_create_exits.py` 回放 | 3 tests OK | — |

输出在 `v1-*/`（`*.ext2.gz` 需 `gunzip -k` 后可复跑）。

## 8. 2026-12-17 模式分流修正

A 复审发现 `old_mode` 未参与分流：默认会接受旧版记录，`--old` 也会接受 v1。
现改为 argparse 显式模式：

- 默认：要求 `fs_received == "4"` 且存在 `route read`，再执行 v1 校验；
- `--old`：要求 `fs_received == "2"` 且不得出现 `route read`，再执行历史校验。

同时增加：重开 inode 与服务请求 inode 一致、`route fs` 收件与 `route read`
四参数一致且唯一、目标块完成恰好一次且在请求之后。新增 8 种模式组合与
3 类反例（错重开 inode、错收件、完成早于交付）单测，双架构证据通过。

修订后在 `3a03e5c` 上以本分支判定器双架构端到端复跑：

| 项目 | RISC-V | LoongArch |
|---|---|---|
| `backend_route --create-exits` | PASS（v1 冷读 164、create-exit 首写 164、换代 14） | PASS |
| `exec_route` | PASS（164/168–170） | PASS（164/168–172） |

输出在 `v1fix-*/`（快照压缩为 `.ext2.gz`）。

## 9. 2026-12-17 在 8a279d0 上的独立双架构证据

按 A 的 #25 第二轮复核，从 `a-three-way-1217` 的联调提交
`8a279d0d058a3c703b0f85dfd7cecb39ca172829` 重新独立运行两端测试，全部
不开 `--preview`。本次不修改已通过的判定器。

本机 `github.com` 的 git 协议暂时不可达；用 GitHub API 按该提交 SHA 取回
提交对象、树和缺失 blob 后在本地复原并校验 SHA 一致（`git cat-file -t` 与
`git rev-parse 8a279d0` 均为该提交），测试在 detached worktree 中执行。

### 9.1 ext2 映射边界测试（`tests/ext2_user_map` + `check_ext2_boundary.py`）

命令（两架构各一次）：

```sh
python3 tests/ext2_user_map/run.py riscv 8a279d0 \
  tests/evidence/proj7-c-ext2-route-proof/a8-map-riscv
python3 tests/integration/check_ext2_boundary.py \
  tests/evidence/proj7-c-ext2-route-proof/a8-map-riscv

python3 tests/ext2_user_map/run.py loongarch 8a279d0 \
  tests/evidence/proj7-c-ext2-route-proof/a8-map-loongarch
python3 tests/integration/check_ext2_boundary.py \
  tests/evidence/proj7-c-ext2-route-proof/a8-map-loongarch
```

结果：RISC-V `ordinary PASS` / `cold PASS` / `PASS inode=15`；LoongArch 同样
`ordinary PASS` / `cold PASS` / `PASS inode=15`。每轮保留：

- `cold.txt`：完整原始串口（含 `audit` 记录和 QEMU 命令行）；
- `ext2.img`：停机后从 `fs.img` 偏移 2000 KiB 截取的 4096 KiB 分区快照；
- `ext2.sha256`：该快照的 SHA-256；
- `check-ext2-boundary.txt`：本轮 `check_ext2_boundary.py` 的输出；
- `stat.txt`、`ordinary.txt`、`revision.txt`、`build.log`。

| 架构 | ext2.img SHA-256 |
|---|---|
| RISC-V | `350d26660426da81e30de3f9d9a79527a2a8f44240a816c3e7474c2d69d662d2` |
| LoongArch | `dfb59b2978e1028235615595415be63359b8ad84553a81d995632eeba31c745d` |

检查输出（两架构一致）：

```text
0+4 fs=6 op=4 fetch=[1, 2, 21, 164] io=[164]
4+1017 fs=6 op=4 fetch=[1, 2, 21, 164] io=[]
2048+1024 fs=6 op=4 fetch=[1, 2, 21] io=[]
13312+1024 fs=10 op=4 fetch=[1, 2, 21, 167] io=[]
274429+3 fs=10 op=4 fetch=[1, 2, 21, 167, 169] io=[]
274432+5 fs=10 op=2 fetch=[172] io=[172]
274437+1 fs=10 op=2 fetch=[172] io=[]
PASS inode=15 snapshot=...
```

#### 三个关键偏移的 op、目标块、设备完成与缓存命中

| 读取 | 请求 op | 目标块 | 设备完成（`io`） | 缓存命中 |
|---|---|---|---|---|
| `274429+3`（迁移范围内） | `4`（`SVC_FS_READ_EXT2_LOGICAL`） | 服务按 inode 15 的间接表（块 167）定位到物理块 **169** | 本请求内无设备完成（`io=[]`） | 命中：紧随其前的 `zeros()` 已读到逻辑块 267，块 169 已在缓冲区缓存 |
| `274432+5`（迁移边界外） | `2`（`SVC_FS_READ_EXT2`，内核保留映射） | 内核映射到物理块 **172**（逻辑块 268；`audit map 9 15 274432 172 0`） | 有：`audit io <token> 10 5 2 172`，冷读完成 | 未命中，触发一次块设备读 |
| `274437+1`（同块尾字节） | `2`（内核保留映射） | 物理块 **172**（`audit map 9 15 274437 172 0`） | 本请求内无设备完成（`io=[]`） | 命中：复用上一请求已装入缓存的块 172 |

结论：偏移 `< 274432`（268 个 1024 字节块）走 op 4 逻辑读，内核 `route map`
零命中；偏移 `>= 274432` 仍走 op 2 映射读并作为正对照。两架构在块号、op
切换点和缓存行为上一致。

### 9.2 ELF 冷读与换代（`tests/exec_route`）

命令：

```sh
python3 tests/exec_route/run.py riscv 8a279d0 \
  tests/evidence/proj7-c-ext2-route-proof/a8-exec-riscv
python3 tests/exec_route/run.py loongarch 8a279d0 \
  tests/evidence/proj7-c-ext2-route-proof/a8-exec-loongarch
```

结果：RISC-V `8a279d0 riscv exec route PASS`；LoongArch
`8a279d0 loongarch exec route PASS`。每轮保留 `kernel-exec.log` 原始串口、
`kernel.log`、`prepare.log`、`elf.ext2`、`routes.csv`、`revision.txt`、
`build.log`。`elf.ext2` 是写入完成、`prepare` 停机后、跟踪冷启动
（`kernel-exec`）前从同一 `fs.img` 偏移 2000 KiB 截取的 4096 KiB 分区
快照；其 SHA-256 为：

| 架构 | elf.ext2 SHA-256（实际停机分区） |
|---|---|
| RISC-V | `f3214594a4096e41f8305b5c6fb3ded7ba1198c5759b820304cb1602427f7f22` |
| LoongArch | `042894c49d88eeabf06afd39e34eec204937a0434153950ddba2cc623d1e7a49` |

`/mnt/go` 冷启动和换代重放读到的数据块集合：RISC-V
`[164, 168, 169, 170]`，LoongArch `[164, 168, 169, 170, 171, 172]`，
与同轮 `elf.ext2` 的块布局一致；`routes.csv` 中 `/mnt/go` 的 `COLD`/`RETRY`
行分别为 7/7 次读（RISC-V）与 9/9 次读（LoongArch），换代阶段服务从
`fs 6` 依次到 `14`、`16`（两架构一致），均通过。
