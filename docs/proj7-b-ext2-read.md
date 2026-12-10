# ext2 普通文件读取验收

生产实现为 `2031b2dec45543cc99f5833d034417d43d7f14fd`，分支为 `b-ext2-read`。它依赖根盘写入和恢复逻辑，已随 [PR #6](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6) 合入主线 `f43ba421`。

应用通过普通描述符读 ext2 文件时，VFS 在 inode 锁内完成块映射。文件层将映射所得的 ext2 块号、块内偏移和长度交给 `SVC_FS`。服务通过缓存读取入口取数据，缓存未命中时由 `SVC_BLOCK` 完成设备访问。根盘写入和这条读取路径共用服务 I/O 门，避免文件服务在独占日志事务内被一个等待读取回复的 inode 阻塞。路径查找、目录读取、ext2 块映射和写操作仍由 VFS 后端执行。

三核 RISC-V 用普通内核写入并覆盖得到 `NEXTDATA`，再冷启动同一盘并重开文件。应用校验完整 8 字节，下一次 read 返回 0。块读取完成后才返回应用，本次块号为 164。判定器在 EOF 阶段检查无文件服务请求，以及块读、块写和其他设备 I/O 三项计数均为 0。基线 `f77ba73` 的应用结果相同，块读取由应用的内核路径发起，新测试因没有文件服务请求而失败。

| 观察点 | 结果 |
| --- | --- |
| 应用重开 | ext2 设备 2，inode 15 |
| 文件服务收到 READ | 应用 PID 9 → 文件服务 PID 6，操作 2，块 164，块内偏移 0，长度 8 |
| 块服务完成读取 | 文件服务 PID 6 → 块服务 PID 5，设备 2，块 164，成功 |
| 应用结果 | 8 字节 `NEXTDATA`，随后 EOF 返回 0 |

[RISC-V 冷启动串口](../tests/evidence/proj7-b-ext2-read/riscv-cold.txt) · [三后端对照](../tests/evidence/proj7-b-ext2-read/riscv-routes.csv)

从包含该分支的仓库根目录复跑。使用 Python 3.12、QEMU 和项目 RISC-V 交叉工具链。A 的验收脚本从固定候选提取生产源码。输出目录须为新目录。

```sh
git fetch origin a-fs-write-acceptance b-ext2-read
proj7_repo=$(git rev-parse --show-toplevel)
proj7_run=$(mktemp -d)
git worktree add --detach "$proj7_run/a" 93fa99c9e2af12483ba8e7095881abd7902b3b0c
python3 "$proj7_run/a/tests/backend_route/run.py" 2031b2dec45543cc99f5833d034417d43d7f14fd "$proj7_run/results"
python3 "$proj7_repo/tests/service/check_ext2_read_route.py" "$proj7_run/results"
git worktree remove "$proj7_run/a"
```

RISC-V 和 LoongArch 的 ext2 专项均通过，覆盖挂载、长文件名、重写、删除、嵌套目录、大文件与 1 MiB 读回。LoongArch 普通内核也通过服务入口权限检查和同盘冷启动 ext2 读回。上表中的进程、请求和设备完成记录来自 RISC-V。

[RISC-V 专项判定](../tests/evidence/proj7-b-ext2-read/riscv-ext2-result.txt) · [LoongArch 专项判定](../tests/evidence/proj7-b-ext2-read/loongarch-ext2-result.txt)

A 已独立复跑双架构 ext2 专项与服务回归，并验证带两个空洞的 4,185 字节文件经 `dup` 别名完成非对齐跨块读、短读和 EOF。[A 的验收记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/32e2cd3577a00017606a090a8038a7e9c8c93477/tests/evidence/proj7-a-b6-ext2-review/README.md)

本轮由 Codex 辅助实现和复跑。
