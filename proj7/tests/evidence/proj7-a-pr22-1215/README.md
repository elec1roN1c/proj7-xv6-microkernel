# A 复审 #22 · 让缺少服务接收记录的集成测试失败

2026-12-15 · [PR #22](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/22) · [合并提交 46e9207](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/46e920759b5fb06f1329bcb6f9ec58a5959d9ee9)

A 的自动化复审在隔离副本上运行。B 的 `a439f00` 基于 `317eafe`。将其与 `9056066` 合并时，`tests/integration/run.py` 和同目录 README 均有冲突。保留主线 `--ack`、`--two-writers` 和相关实验说明，加入 B 的三卷强制检查、创建与首写换代、FAT32 覆写退出。合并前测试脚本取自最终合并树，生产代码固定在 `9056066`，合并未改 `src/`。

## 发现的问题和处理

B 的原检查已验证请求号、调用者和服务换代，但更换目标文件后仍可能通过。以 #20 的 RISC-V 原始串口为输入，改变第二次创建的父目录、首写 inode、重开 inode，删除重开 inode，或改错根盘最终读取的 inode、偏移，六个反例在修复前均未被拒绝。见归档内 `red.txt`。

合入时增加父目录一致性、两次首写与创建及重开的文件身份校验。根盘核对 inode 和零偏移。挂载卷的读请求使用物理块与块内偏移，要求命中首写阶段该服务发出的成功写块记录，允许 FAT32 使用半块偏移。此项只证明块在此次写集合内，正常覆写的冷读映射仍由独立检查器核对。修复后六份原始串口、十三个异常子用例均符合预期，另有十项写追踪单测通过。

## 同次复跑

| 配置 | 架构 | 三卷目标阶段有接收及目标卷写 | 创建和首写换代 | ELF 记录 | ext2 / FAT32 覆写 | 排队双写者 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 默认 | RISC-V | 9/9 | 12/12 | 7 | 4/4、4/4 | 14/14 |
| 默认 | LoongArch | 9/9 | 12/12 | 7 | 4/4、4/4 | 14/14 |
| 双槽、合并、扇区确认 | RISC-V | 9/9 | 12/12 | 7 | 4/4、4/4 | 未启用该测试 |
| 双槽、合并、扇区确认 | LoongArch | 9/9 | 12/12 | 7 | 4/4、4/4 | 未启用该测试 |

四组均产出 42 行文件表，根盘三窗口和两处块服务 ACK 故障都通过。表内只计观察器捕获的单块 1 KiB I/O。`--two-writers` 检查排队，不等于强制合并提交。此次只复审测试和文档，未重跑北航 22 项及完整 usertests，另见[相同生产源码的回归](../proj7-a-sector-ack-1215/README.md)。

[原始记录](logs.tar.gz) 包括 `main-*`、`exp-*` 的串口、CSV、执行输出、单测和两组历史反例。未打包磁盘镜像。`adafbea` 在缺少 xv6 创建接收记录时失败，`b4ccb16` 在 /init 未送达文件服务时失败。两次均核对了错误原因。

## 在开发容器中复跑

从 `46e9207` 检出，在仓库根目录运行。负对照另需两份历史提交，步骤见[集成说明](../../integration/README.md#来源与负对照)。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
python3 tests/integration/test_fs_write_trace.py
python3 tests/backend_route/test_create_exits.py
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" 9056066 "$out/main-$arch" --ack --two-writers
  CPPFLAGS="-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_SECTOR_ACK" \
    python3 tests/integration/run.py "$arch" 9056066 "$out/exp-$arch" --ack
done
```

本次 AI 辅助记录见[下一阶段任务](../../../docs/team-progress/next.md#本次自动化工作)。队员本人复验单独登记。
