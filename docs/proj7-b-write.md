# B 根盘单块写入与持久收据

依据 [Issue #4](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/4)，从主线 `2e2c893` 的独立分支 `b-filesystem-write` 推进。A 的验收固定在 `9fd7f25`，只从候选取生产代码。

1. 用 A 的脚本验证基线。普通读写和读服务换代应通过，目标 WRITE 应尚未送达注册的 SVC_FS。
2. 将普通文件描述符上落在一个已分配块内的写入交给 SVC_FS。空文件首写、跨块写入与需分配块的写入继续走现有路径。打开描述符持有请求号和共享偏移。只允许一笔受保护的写入等待服务处理，从而收据只需一个槽。客户端释放 inode 锁后才发送 WRITE。
3. 在内核按当前服务 PID、已投递的内核 IPC 和原请求上下文验证写入。SVC_FS 决定何时提交事务，内核复用 VFS、日志、缓冲缓存和已经接入 SVC_BLOCK 的块 I/O。只在日志提交完成后回复成功。
4. 收据放在根盘超级块的保留区，与数据和 inode 更新进同一笔日志事务。回复丢失时用原请求号查 STATUS，再执行可重试的 ACK。确认结果后推进共享偏移。下一笔受保护写入可覆盖上一次记录。
5. 首次交接用三核 RISC-V 验证提交后丢回复窗口。核对新旧 PID、原请求号、原调用返回 4、别名在偏移 8 写一次 `!`。验证故障快照上的收据和 `headtail`，以及最终同盘重启后的 `headtail!`。记录候选 SHA、命令与串口。
6. 扩展到提交事务前退出及 ACK 回复前退出。按同样规则检查返回值、偏移和盘面，再在 LoongArch 复跑。C 的块服务在途换代由 C 的分支跟进。

## 写入与恢复设计

普通应用通过 `write()` 进入内核文件层。文件层从打开描述符取得当前偏移，复制用户数据，将请求连同写入数据发给注册的 `SVC_FS`。ID 的高 32 位是打开描述符身份，低 32 位是一笔写入的序号。通过 `dup` 或 `fork` 共享的描述符共用身份、序号和偏移。

`SVC_FS` 收到请求后，调用受限入口 `fs_write_request`。内核要求调用者是当前就绪的文件服务，核对已投递消息的发送方、接收方、令牌和全部参数，并从原 IPC 取数据。文件和 inode 来自内核记录，服务不能用这个入口指定任意文件或块。

WRITE 在一笔独占日志事务中记录数据块、inode 块和收据块。服务在 `end_op()` 确认事务安装完成后才能回复成功。收到 WRITE 后退出的服务无法触发内核重发这笔 WRITE。回复丢失时按原请求号发 STATUS，再发送可重试的 ACK。内核在事务结束后按实际提交字节数结算共享偏移一次，之后重试 STATUS 或 ACK 均不重复推进。

根盘只保留一笔待确认的受保护写入。原调用者退出或 STATUS/ACK 返回未知时，内核继续持有这笔请求和打开描述符。下一位通过同一描述符或另一文件发起受保护写入的调用者，先沿用原请求号完成 STATUS 和 ACK，再提交新写入。只要旧请求仍未结清，新写入就返回未知，并保留盘面记录。普通根盘读可以并发排队，写入和 `O_TRUNC` 先等待这些读取完成，然后独占根盘文件 I/O。取锁早于日志操作和 inode 锁。

查询收据时，全零表示空槽。字段有效且已确认的不同请求，以及本次启动前留下的有效记录，可判为旧记录。格式无效、同号字段不符或属于另一笔仍未确认请求的收据返回未知，保留待恢复请求。重启回放后，内核以现存有效收据的打开身份作为新身份分配的起点。

VFS、日志回放与收据事务由内核执行，设备访问沿用主线 `SVC_BLOCK`。本轮范围是 xv6 根盘文件内已有块上的小写入。这包含覆盖已有内容，以及从块内的 EOF 继续追加。需分配块或跨块的写入保持原来的内核路径。

## 收据盘面布局

- 根盘块号 1，块内字节偏移 64，磁盘绝对偏移 1088。收据长 32 字节，使用小端序。xv6 原超级块头占用块内字节 0 至 31。
- 下表的字段偏移相对于收据起点。完整格式可用 Python 的 `<IIQIIIi` 解包。

| 偏移 | 字节数 | 字段 | 含义 |
| --- | ---: | --- | --- |
| 0 | 4 | magic | `0x31525746`，原始字节为 `FWR1` |
| 4 | 4 | state | `1` 为已提交待 ACK，`2` 为已 ACK |
| 8 | 8 | id | 逻辑请求号，高 32 位为打开描述符身份 |
| 16 | 4 | inum | xv6 根盘 inode 号 |
| 20 | 4 | offset | 原写入起点，单位为字节 |
| 24 | 4 | count | 请求字节数 |
| 28 | 4 | result | 已提交字节数，带符号 |

## 验收与复跑

生产源码候选为 `d9b7481fa2215e92df8b72738a73238ab47ecb80`。A 的验收固定使用 `9fd7f257f95c0c5ab32c7d655c0ffde44a65f358`。主线 `2e2c893` 的同一套 RISC-V 验收退出码为 2，显示普通读取已到服务，目标 WRITE 尚未进入服务。

在当前仓库执行以下命令。每次运行传一个不存在的输出目录。双架构需要各自的交叉工具链和 QEMU。

```sh
candidate=d9b7481fa2215e92df8b72738a73238ab47ecb80
acceptance=9fd7f257f95c0c5ab32c7d655c0ffde44a65f358
repo="$(git rev-parse --show-toplevel)"
out="$(mktemp -d)"
git fetch origin a-fs-write-acceptance
git worktree add --detach "$out/a" "$acceptance"
python3 "$out/a/tests/service/run_fs_write.py" riscv "$out/riscv" --candidate "$candidate"
python3 "$repo/tests/service/audit_root_write.py" "$out/riscv/observed" commit
```

三窗口扩展复用 A 的脚本和普通应用，将故障注入保持在测试内核里。

```sh
git -C "$out/a" apply --unidiff-zero "$repo/tests/evidence/proj7-b-formal-write/a-extra-windows.patch"
for arch in riscv loongarch; do
  python3 "$out/a/tests/service/run_fs_write.py" "$arch" "$out/all-$arch" \
    --candidate "$candidate" --extra-windows
  python3 "$repo/tests/service/audit_root_write.py" "$out/all-$arch/before" before
  python3 "$repo/tests/service/audit_root_write.py" "$out/all-$arch/observed" commit
  python3 "$repo/tests/service/audit_root_write.py" "$out/all-$arch/ack" ack
  python3 "$out/a/tests/service/run_pairread.py" "$arch" "$out/pair-$arch" --candidate "$candidate"
done
git worktree remove --force "$out/a"
```

两架构在三核下均通过。串口中的旧服务 PID 为 6，新 PID 为 9，监管器 PID 为 3。原请求号为 `4294967297`，后续别名请求号为 `4294967298`，两者共用打开身份 1。

| 旧服务退出位置 | 新服务对原请求 | 原 write 返回 | 别名起点 | 停点文件与收据 | 最终同盘重启 |
| --- | --- | ---: | ---: | --- | --- |
| 收到 WRITE，事务尚未开始 | STATUS 返回 -2，再 ACK | -1 | 4 | `head`，无原收据 | `head!` |
| 文件与收据已提交，WRITE 尚未回复 | STATUS 返回 4，再 ACK | 4 | 8 | `headtail`，状态 1，偏移 4，长度及结果均为 4 | `headtail!` |
| ACK 已持久化，ACK 尚未回复 | 原 ACK 重试返回 4 | 4 | 8 | `headtail`，同一收据状态 2 | `headtail!` |

宿主检查了六个停点副本和最终盘。提交后丢回复的快照还核对了已清空的日志头，以及该事务留下的三个日志块副本。副本分别与正式位置的数据块、inode 块和超级块逐字节相同。A 的双客户端读取在两个架构上各通过一轮正常读取和三轮文件服务换代。

- RISC-V [串口](../tests/evidence/proj7-b-formal-write/riscv-serial.txt) · [盘面检查](../tests/evidence/proj7-b-formal-write/riscv-disk.txt)
- LoongArch [串口](../tests/evidence/proj7-b-formal-write/loongarch-serial.txt) · [盘面检查](../tests/evidence/proj7-b-formal-write/loongarch-disk.txt)

兼容性矩阵 22/22，两个架构的块服务专项测试通过，三核完整 `usertests` 各 69/69。RISC-V `persist` 初次并行运行时，下一条命令回显插入上一条的输出。它在同一源码上单独复跑通过。[回归记录](../tests/evidence/proj7-b-formal-write/regression.txt)

## PR #6 审阅后的验证

宿主测试直接调用生产写入恢复代码，覆盖收据分类、原写者在 ACK 前退出、另一文件在 ACK 未决时被拦住，以及别名用原请求身份结清后只推进一次共享偏移。

```sh
cc -std=gnu11 -fno-builtin -ffunction-sections -fdata-sections \
  -Wl,--gc-sections -o /tmp/proj7-root-write-test tests/service/root_write_test.c
/tmp/proj7-root-write-test
```

修订版本在 RISC-V 和 LoongArch 上复跑上述三个服务故障窗口及普通读写、共享描述符和同盘重启。在两架构另用临时测试内核，在原写者的 WRITE 已提交且尚未回复时终止写者，并让另一文件的第一次 STATUS 查询返回未知。随后核对别名使用原请求号查询和确认、从偏移 8 追加一次，以及第二个文件在确认完成后才覆盖收据。两边均通过。

## 回归中发现的问题

第一版允许 `O_TRUNC` 在选择写入路径后释放目标块，导致 `truncate3` 里的 10 字节写入偶尔返回 -1。截断现在与根盘写入共用互斥范围，并在事务外取锁。早期修复还把并发读取串行化，A 的 `pairread` 故障内核等待第二个读请求入队时超时。改为共享读和独占写之后，两个读请求可以在不同 inode 上分别保持已投递和排队状态，两个架构均复验通过。

本次由 Codex 辅助起草代码、补充故障用例和整理结果。实现沿用团队议定的收据协议、IPC 和块服务。A 随后从同一生产提交独立完成[双架构故障窗口验收](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/3b94e0d88bc162c596fee1b2ef3957b17ac24228/tests/evidence/proj7-a-formal-write/first-candidate/README.md)和[完整回归](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/1ddb612171409b44632cf0cd1ce348cc3fc460bf/tests/evidence/proj7-a-formal-write/full-regression/README.md)。
