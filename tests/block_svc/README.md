# block_svc

用户态块设备服务 `SVC_BLOCK` 的功能与重启验收。

## 负载

- `blkprobe`：通过 IPC 直接向块服务读三个后端的第一个超级块，核对
  xv6 `0x10203040`、ext2 `0xEF53`、fat32 `0xAA55`。它不经过内核 VFS，
  用来证明服务确实拥有设备队列。
- `blkfault`：读一次根盘超级块，记录代际；`kill` 块服务，等待监管器
  拉起替换代；从新进程再读同一块并核对内容。

## 运行

```sh
make block_svc && make run
make loongarch_block_svc && make run
# 或
bash tests/block_svc/run.sh riscv
bash tests/block_svc/run.sh loongarch
```

## 断言

成功串口包含一次 `svcblock: mapped`、一次 `svcblock: ready`、
`blkprobe: PASS`、`blkfault: old=...`、`blkfault: new=...`、`blkfault: PASS`；
失败串口不得出现 `panic:`、`kerneltrap` 或程序的 `FAIL`。

原始日志在 `logs/<架构>.log`。
