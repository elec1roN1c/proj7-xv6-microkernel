# A 独立复验 B 的首个正式写入候选

生产源码固定为 `d9b7481fa2215e92df8b72738a73238ab47ecb80`。先用 A 的原版工具 `9fd7f25` 和新磁盘在三核 RISC-V 运行提交后丢回复，审计停点盘和重启盘。然后在单独的 A 工具检出应用 B 的 `f8db5d2` 提供的测试补丁，再独立构建和运行双架构三个窗口；生产源码树始终相同。宿主盘面审计使用该交接提交中的 `audit_root_write.py`。候选前的主线对照在同一套 A 工具中返回 `NOT REACHED`。[主线与实验后端对照](../integrated-controls/README.md) · [B 的协议、收据布局和逐项复跑命令](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/f8db5d2aaada14e26984b6e8b3080a6f2a8f62be/docs/proj7-b-write.md)

| 故障窗口 | 应用原写入返回值 | 停点盘的文件及原请求收据 | 别名追加偏移 | 同盘重启 |
| --- | ---: | --- | ---: | --- |
| 提交前 | -1 | `head`，收据槽全零 | 4 | `head!` |
| 提交后、WRITE 回复前 | 4 | `headtail`，收据已提交、待 ACK | 8 | `headtail!` |
| ACK 已落盘、回复前 | 4 | `headtail`，收据已 ACK | 8 | `headtail!` |

两架构均为 inode 46。提交后丢回复时，旧文件服务 PID 6 收到原请求 4294967297；磁盘绝对偏移 1088 的收据记录同一请求号、偏移 4、长度 4、结果 4。停点时日志已安装，宿主核对了日志中留下的三个块副本与正式位置的超级块、inode 块和文件数据块一致。替换服务 PID 9 处理原请求的 STATUS 和 ACK，原 WRITE 未重发。随后来自同一打开身份的别名请求 4294967298 在偏移 8 写入一次。双架构另各跑一次普通双客户端读和三次文件服务换代，八次均通过。[RISC-V 首跑](riscv-first.txt) · [RISC-V 三窗口与读恢复](riscv.txt) · [LoongArch 三窗口与读恢复](loongarch.txt)

RISC-V 首跑的两份原盘已压缩归档，校验和针对解压后的镜像。[WRITE 回复前停点盘](riscv-first-at-window.img.gz) · [普通内核同盘重启后的盘](riscv-first-disk.img.gz) · [SHA-256](SHA256SUMS)

验收范围是现有数据块内的普通小写入和上述文件服务故障窗口。块服务在途换代由 C 独立交付，本轮未重跑候选的完整 `make verify-all`。
