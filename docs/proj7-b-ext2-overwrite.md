# ext2 已有数据块覆写

本项从 #9 合入后的主线 `638ed5a` 独立开发。生产候选为 `43ae20cc6f1f76edebf742f6a3c80efa39fdc7bd`，对应 [Issue #10](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/10) 第二项。

普通文件写入完全落在文件现有长度范围内、且只涉及一个已分配数据块时，VFS 在共享 I/O 写门及 inode 锁下解析块号，并把原始写入数据交给 `SVC_FS`，操作码为 `0x4605`。受限写入口将服务操作绑定到内核发出的原 IPC 请求和快照，只更新该块对应的字节。设备 2 的写入经缓存和 `SVC_BLOCK` 完成。分配、扩展文件、跨块写和 inode 元数据更新仍走原 VFS 路径。

同一内核中，文件服务收到请求后退出时，内核等待已经获准执行的操作完成，再按结果结算一次共享偏移。已送达的文件写入不会重发。成功块回复加上仍在内存中的结算记录，可确认本次写入。ext2 这一范围没有 xv6 根盘的持久收据。设备尚未确认时突然断电、内核退出或遇到硬件错误，不能从丢失的回复确定提交与否，也没有故障后跨启动查询原请求结果的接口。双架构都验证了文件服务退出，切断整机的窗口不在本轮覆盖内。

| 测试场景 | 应用返回与共享偏移 | 重开与同盘冷启动 |
| --- | --- | --- |
| 偏移 0 正常覆写 | 返回 4，别名读出 `DATA` 和 EOF | `NEXTDATA`，EOF |
| 偏移 1，服务收到请求后、进入写入口前退出 | 返回 -1，无设备写，别名读出 `eedDATA` 和 EOF | `seedDATA`，EOF |
| 偏移 2，写完成但文件服务回复前退出 | 返回 4，设备写一次，别名读出 `TA` 和 EOF | `seNEXTTA`，EOF |

RISC-V 和 LoongArch 上的普通内核对照和三组观测用例均通过。正常覆写的文件请求由 PID 9 发给 PID 6，对应块 164、偏移 0、长度 4。串口记录 PID 5 完成设备 2 的块 164 写入后，应用返回 4。旧主线通过应用内容对照，同一判定器因无文件服务请求而拒绝。两种架构的 ext2 专项、服务回归、三后端普通/观测内核对照和 ext2 冷读检查均通过。

| 架构 | 正常覆写 | 写前退出 | 写后退出 |
| --- | --- | --- | --- |
| RISC-V | [写入](../tests/evidence/proj7-b-ext2-overwrite/riscv-observed-0-write.txt) · [冷启动](../tests/evidence/proj7-b-ext2-overwrite/riscv-observed-0-cold.txt) | [写入](../tests/evidence/proj7-b-ext2-overwrite/riscv-observed-1-write.txt) · [冷启动](../tests/evidence/proj7-b-ext2-overwrite/riscv-observed-1-cold.txt) | [写入](../tests/evidence/proj7-b-ext2-overwrite/riscv-observed-2-write.txt) · [冷启动](../tests/evidence/proj7-b-ext2-overwrite/riscv-observed-2-cold.txt) |
| LoongArch | [写入](../tests/evidence/proj7-b-ext2-overwrite/loongarch-observed-0-write.txt) · [冷启动](../tests/evidence/proj7-b-ext2-overwrite/loongarch-observed-0-cold.txt) | [写入](../tests/evidence/proj7-b-ext2-overwrite/loongarch-observed-1-write.txt) · [冷启动](../tests/evidence/proj7-b-ext2-overwrite/loongarch-observed-1-cold.txt) | [写入](../tests/evidence/proj7-b-ext2-overwrite/loongarch-observed-2-write.txt) · [冷启动](../tests/evidence/proj7-b-ext2-overwrite/loongarch-observed-2-cold.txt) |

在分支检出目录用项目开发容器、Python 3.12 和两套工具链复跑。

```sh
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/ext2_overwrite/run.py "$arch" 43ae20c "$out/$arch" || exit 1
  python3 tests/backend_route/run.py 43ae20c "$out/route-$arch" --arch "$arch" || exit 1
  python3 tests/service/check_ext2_read_route.py "$out/route-$arch" || exit 1
done
```

Codex 辅助实现、测试和整理结果。上表为 B 分支实测，待 A 独立审阅。
