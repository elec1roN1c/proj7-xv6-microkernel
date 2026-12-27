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

## 在途换代（proj7 C · issue #5）

`run_inflight.py` 把 `src/` 复制到临时目录，在测试构建的 `svcblock` 中注入
`SVC_BLOCK_ARM` 和四个故障点：真正发布前（`a->idx` 前进前）、索引已发布但
未 `dev_kick`、`dev_kick` 后、设备状态为 0 完成并 `dev_ack` 后回复前。
`blkinflight` 在每个点之后等待替换代 READY，再读回同一块 1（xv6 超级块）
并校验 magic；写场景对 `FAT32DEV` 的 scratch 块使用每个窗口独立的模式，
写入前确认盘面没有该模式，写入后逐字节读回。

```sh
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-riscv --arch riscv
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-loongarch --arch loongarch
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-control-riscv --arch riscv --control
```

`--control` 把点 2 的旧写和新代写都替换成读 scratch 块；双架构都应在点 2
失败。双架构证据、负对照与结果表见 `../evidence/proj7-c-block-inflight/`。
注入副本仅对本次测试放开用户写准入；生产 `svcblock` 的写准入不变。

## 块服务审查回归

在开发容器内从仓库根目录运行以下命令。宿主测试将实际服务循环链接到内存中的设备与 IPC 替身。每个架构配置各执行十次请求，逐次核对返回值、换算后的扇区、附件访问次数和队列提交次数。第一位客户端的回复返回失效，后续客户端由同一轮服务循环处理。另用仓库的来宾 IPC 测试核对真实调用方退出后的回复行为。

```sh
out=$(mktemp -d)
for arch in riscv loongarch; do
  cc -DARCH_$(echo "$arch" | tr '[:lower:]' '[:upper:]') -fno-builtin -Isrc tests/block_svc/policy.c -o "$out/policy"
  "$out/policy"
  bash tests/ipc/run.sh "$arch"
done
```

下面的复位测试在临时副本中延迟设备状态读取，跨过快速轮询上限和两个时钟节拍。串口应依次出现 `reset delayed`、`resuming hardware status reads`、替换服务的 `mapped` 和 `blkfault: PASS`。

```sh
work=$(mktemp -d)
git archive HEAD | tar -x -C "$work"
(cd "$work" && patch -p1 < tests/block_svc/reset-delay.patch &&
  bash tests/block_svc/run.sh riscv && bash tests/block_svc/run.sh loongarch)
```
