# proj7 C · 块服务在途换代证据（PR #8 修订）

本目录记录 `SVC_BLOCK` 在**块请求在途**时被终止、监管器拉起替换代后，
新代重读同一已知块（以及重新写/读 scratch 块）的双架构结果。

本版按 A 的 PR #8 复审修订：

- 把“真正发布前”和“索引已发布、尚未通知”拆成两个故障点；
- 写场景的每个窗口使用独立的新代模式，并检查写入前盘面不得已是该模式；
- 完成窗口只统计设备状态为 0 的成功完成。

## 候选

生产/测试代码提交以以下命令为准：

```sh
git log -1 --format=%H -- src/user/blkinflight.c
```

测试入口：`tests/block_svc/run_inflight.py`。生产 `svcblock` 不实现
`SVC_BLOCK_ARM`；脚本把 `src/` 复制到临时目录后注入故障点，因此普通构建
与生产语义不受影响。

## 故障点

测试构建的 `svcblock` 在收到 `SVC_BLOCK_ARM` 后，于下一个块请求的以下位置
退出：

| 点 | 位置 | 含义 |
|---|---|---|
| 1 | 写 avail ring 后、`a->idx` 前进前 | 真正的发布前窗口，设备看不到该请求 |
| 2 | `a->idx` 前进后、`dev_kick` 前 | 索引已发布，尚未通知设备 |
| 3 | `dev_kick` 后 | 请求已在设备队列中 |
| 4 | 完成、读取状态为 0 并 `dev_ack` 后、`ipc_reply` 前 | 设备成功完成，回复尚未送达 |

点 4 若读到非零设备状态，会单独记录 `fault completion nonzero` 并退出；
判定器只把 `fault after completion status=0` 计入成功完成窗口。

## 结果

读场景：`ROOTDEV` 块 1，校验 xv6 超级块 magic `0x10203040`。

| 架构 | 点 1 old→new | 点 2 old→new | 点 3 old→new | 点 4 old→new |
|---|---|---|---|---|
| RISC-V | 5→9 | 9→10 | 10→11 | 11→12 |
| LoongArch | 5→9 | 9→10 | 10→11 | 11→12 |

写场景：`FAT32DEV` 块 65535 scratch。每个点使用独立新代模式
`0xa5+point+i`；在途写结果按“未知”处理，新代重新写入并逐字节读回。

| 架构 | 点 1 old→new | 点 2 old→new | 点 3 old→new | 点 4 old→new |
|---|---|---|---|---|
| RISC-V | 12→13 | 13→14 | 14→15 | 15→16 |
| LoongArch | 12→13 | 13→14 | 14→15 | 15→16 |

原始串口：[RISC-V](riscv.txt) · [LoongArch](loongarch.txt)
判定器输出：[RISC-V](riscv-run.txt) · [LoongArch](loongarch-run.txt)

## 负对照

`--control` 把点 2 的旧写和新代写都替换成“读 scratch 块”，使盘面保留点 1
的数据；测试必须在点 2 失败。

| 架构 | 结果 | 串口 |
|---|---|---|
| RISC-V | 点 2 正确失败，判定器 PASS | [control.txt](control.txt) |
| LoongArch | 点 2 正确失败，判定器 PASS | [control-loongarch.txt](control-loongarch.txt) |

判定器输出：[RISC-V](control-run.txt) · [LoongArch](control-la-run.txt)

## 复跑

```sh
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-riscv --arch riscv
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-loongarch --arch loongarch
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-control-riscv --arch riscv --control
```

判定器要求每个故障点标记各出现两次（读、写各一次）、`blkinflight: PASS`
一次，并拒绝 `panic:`、`kerneltrap` 和任一 `point=N failed`。负对照要求
`control scratch read replaces write` 两次、`write point=2 failed` 一次，
并拒绝 `blkinflight: PASS`。

## 边界

- 这是直接块客户端的验收，不经过内核 VFS；正式 `SVC_FS` 写入与收据语义
  由 B 的服务单独验收。
- 写入场景验证的是“在途写结果未知 + 新代可继续写/读同一块”，不宣称
  断电崩溃一致性。
- 测试构建放开了用户写准入，仅用于注入；生产准入由 PR #3 的边界用例覆盖。
