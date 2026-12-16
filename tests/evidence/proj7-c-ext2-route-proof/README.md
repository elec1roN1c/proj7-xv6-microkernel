# proj7 C · ext2 读路由证明（c-ext2-route-proof）基线

2026-12-16 · 分支 `c-ext2-route-proof` · 基线 `46e9207`。
目标见 [接口 v1](../../../docs/proj7-ext2-logical-read.md) 与
[团队排期](../../../docs/team-progress/next.md)。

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
