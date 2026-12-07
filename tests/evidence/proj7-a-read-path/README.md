# 普通文件冷读经过两个用户态服务

集成提交 `3b458f86b6d54500da2ae410ca102fff3aeafef6` 的两个父提交是 C 的 `c0e5830` 和 B 的 `1314167`。块服务与文件服务使用原来的角色号 3 和 4。C 的设备系统调用保留 38–42，B 的 `fs_read_block` 在本集成分支重新编号为 43，服务程序和内核随同一份头文件重建。两项必需服务均从内嵌 ELF 启动并报告就绪，之后内核初始化根文件系统。

| 架构 | 冷读 | 立即重读 | 普通内核回归 |
| --- | --- | --- | --- |
| RISC-V | inode 44，数据块 1494，从块服务取回一次 | 同一数据块零次块服务读取，字节相同 | `block_svc`、`service` 通过 |
| LoongArch | inode 44，数据块 1666，从块服务取回一次 | 同一数据块零次块服务读取，字节相同 | `block_svc`、`service` 通过 |

每次从新镜像启动三核 QEMU。根目录中预置了 62 字节的 `chainproof`。冷读时普通 `cat`（PID 8）向文件服务（PID 6）请求偏移 0 的全部 62 字节。文件服务的块请求经块代理发送，真实块服务（PID 5）成功回复。宿主按本次请求的 inode 编号读取原始镜像的 inode 表，独立找到数据块号、文件长度和预期字节，再核对该块的成功回复位于文件请求开始和返回之间。随后的 `cat`（PID 9）仍收到文件服务回复，输出同样的内容。两次读取均在普通 shell 提示符返回时完成。[RISC-V 串口](riscv.txt) · [LoongArch 串口](loongarch.txt)

两层 IPC 的观测包装仅链接进测试内核。另从同一份生产源码启动普通内核，分别跑了块设备探测及空闲重启、文件服务读恢复及已有代理用例。[RISC-V 普通内核串口](riscv-regression.txt) · [LoongArch 普通内核串口](loongarch-regression.txt)

在项目开发容器中，从本集成分支的 Git 检出根目录执行。读取验收脚本从当前提交导出 `src/`，在私有目录构建，输出目录使用新路径。

```sh
out=$(mktemp -d)
for arch in riscv loongarch; do
  python3 tests/read_path/run.py "$arch" "$out/$arch"
  bash tests/block_svc/run.sh "$arch"
  bash tests/service/run.sh "$arch"
done
```

本轮覆盖普通文件读取和上述定向回归。两架构的完整 `make verify-all` 已通过。[固定集成提交的完整回归](full-regression/README.md)。正式写入、同请求号收据和写入回复丢失后的恢复需在 B 提供写入候选后单独验收。
