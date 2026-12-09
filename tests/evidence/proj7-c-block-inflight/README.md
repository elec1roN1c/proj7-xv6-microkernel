# proj7 C · 块服务在途换代证据

本目录记录 `SVC_BLOCK` 在**块请求在途**时被终止、监管器拉起替换代后，
新代重读同一已知块（以及重新写/读 scratch 块）的双架构结果。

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
| 1 | `dev_kick` 之前 | 请求已被服务接收，尚未提交设备 |
| 2 | `dev_kick` 之后 | 请求已在设备队列中 |
| 3 | 完成回收后、`ipc_reply` 之前 | 设备已完成，回复尚未送达 |

每个点之后 `blkinflight` 等待新代 READY，再读回同一块：

- 读场景：`ROOTDEV` 块 1，校验 xv6 超级块 magic `0x10203040`；
- 写场景：`FAT32DEV` 块 `FAT32_BLOCKS-1`（65535，镜像末尾 scratch），
  在途写结果按“未知”处理；新代重新写入 `0xa5` 模式并逐字节读回校验。

注入副本仅对本次测试放开了“用户写需内核来源”的准入检查；生产
`svcblock.c` 的该检查保持不变，PR #3 已另行验收。

## 结果

| 架构 | 点 1 old→new | 点 2 old→new | 点 3 old→new | 读 magic | 写回读 |
|---|---|---|---|---|---|
| RISC-V | 5→9 | 9→10 | 10→11 | `0x10203040` | PASS |
| LoongArch | 5→9 | 9→10 | 10→11 | `0x10203040` | PASS |

写场景在同一启动内继续：

| 架构 | 点 1 old→new | 点 2 old→new | 点 3 old→new | scratch 块 |
|---|---|---|---|---|
| RISC-V | 11→12 | 12→13 | 13→14 | 65535 |
| LoongArch | 11→12 | 12→13 | 13→14 | 65535 |

原始串口：[RISC-V](riscv.txt) · [LoongArch](loongarch.txt)
判定器输出：[RISC-V](riscv-run.txt) · [LoongArch](loongarch-run.txt)

## 复跑

```sh
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-riscv --arch riscv
python3 tests/block_svc/run_inflight.py /tmp/proj7-c-inflight-loongarch --arch loongarch
```

判定器要求每个故障点标记各出现两次（读、写各一次）、`blkinflight: PASS`
一次，并拒绝 `panic:`、`kerneltrap` 和任一 `point=N failed`。

## 边界

- 这是直接块客户端的验收，不经过内核 VFS；正式 `SVC_FS` 写入与收据语义
  由 B 的服务单独验收。
- 写入场景验证的是“在途写结果未知 + 新代可继续写/读同一块”，不宣称
  断电崩溃一致性。
- 测试构建放开了用户写准入，仅用于注入；生产准入由 PR #3 的边界用例覆盖。
