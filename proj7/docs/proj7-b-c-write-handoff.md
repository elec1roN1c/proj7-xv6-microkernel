# 根盘正式写入与块服务换代联测

B 的生产候选为 `f77ba73dbbcbc8e8bb3e3ae4b8080a47becdb649`，对应 PR #6。C 的独立验收候选为 `7cfb9f69`，驱动故障注入按 Issue #5 推进。首例沿用 A 的 RISC-V 三核 `vfsroute` 测例。普通应用用根盘文件 `/rt.bin` 写入 `seedDATA`，关闭后以 `O_WRONLY` 重开，在偏移 0 用 `NEXT` 覆写 4 字节。重开时避免 `O_TRUNC`，保留要覆写的数据块。

无故障对照已实测 WRITE 和 ACK 使用同一 ID `4294967297`。文件 inode 为 46，WRITE 偏移 0、长度 4，应用返回 4。同一镜像上取到收据 `(0x31525746, 2, 4294967297, 46, 0, 4, 4)`，日志头计数为 0。用普通内核冷启动该镜像后应用读回 `NEXTDATA`，下一次 read 返回 0。[覆写串口](../tests/evidence/proj7-b-c-write-handoff/riscv-overwrite.txt) · [收据和盘面](../tests/evidence/proj7-b-c-write-handoff/riscv-disk.txt) · [普通内核冷启动串口](../tests/evidence/proj7-b-c-write-handoff/riscv-cold.txt)

联测记录文件服务收到的 WRITE ID、inode、偏移和长度，并沿该 ID 关联 STATUS 和 ACK。ID 高 32 位是打开文件的身份，低 32 位是该次打开的请求序号。联测以实际 ID 为准。块服务的请求 ID 单独记录，用块号和触发阶段关联文件请求。

| 可证明的结果 | 应用与共享偏移 | 收据和同盘冷启动 |
| --- | --- | --- |
| 文件事务已提交且原请求完成确认 | write 返回 4，共享偏移为 4 | 收据 ID 与原 WRITE 相同，inode、偏移 0、长度 4、结果 4 匹配，ACK 后状态 2。读回 `NEXTDATA` 后 EOF |
| 文件事务确定未提交 | write 返回 -1，共享偏移仍为 0 | 日志恢复后没有该 ID 的完成收据，读回 `seedDATA` 后 EOF |
| 证据不足 | 记录实际返回值，未知为 -3。保留待确认请求，单独核对已知提交字节对应的偏移 | 保存原始收据和日志头，重启后保留实际字节，不根据单个设备回复推定提交结果 |

收据在根盘块 1 的块内偏移 64，磁盘偏移 1088，格式为小端 `<IIQIIIi`。字段依次是魔数、状态、请求 ID、inode、写入偏移、长度、返回值。盘面应在后续正式写入前取样。已提交待确认状态是 1，确认完成是 2。用普通内核同盘重启完成必要的日志回放后再核对最终文件和收据。请保留设备复位完成和新代 READY 的先后，以及被切断的块属于日志数据、日志头还是正式落盘。原块请求结果未知时，文件层按收据和日志证据判定。

在包含 A 验收代码的工作树中，用 Python 3.12、RISC-V 工具链和 QEMU 复跑无故障串口。以下命令会生成三个后端的结果，根盘覆写请求见 `kernel-route-xv6-new.txt`。

```sh
python3 tests/backend_route/run.py f77ba73dbbcbc8e8bb3e3ae4b8080a47becdb649 "$(mktemp -d)/results"
```

联测镜像可用 Python 的 `struct.unpack_from("<IIQIIIi", data, 1088)` 解码收据。保留切断时的镜像，再从副本启动普通内核，便于分别检查切断时和回放后的数据。

[A 的双架构根盘复验、原请求号和盘面](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/93fa99c9e2af12483ba8e7095881abd7902b3b0c/tests/evidence/proj7-a-pr6-revision/README.md) · [C 的联测任务](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/5#issuecomment-7571620543)
