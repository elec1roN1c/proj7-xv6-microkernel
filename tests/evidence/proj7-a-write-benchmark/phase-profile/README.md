# 四字节覆写的 WRITE 与 ACK 耗时

A 在 B 的 PR #6 候选 `67aa833bea5551d8757eae360999a09fdb1058cf` 上，用同一台主机、基线容器和上轮负载运行三核 QEMU。北京时间 2026-12-08 22:25:41 至 22:26:40，两架构依次测单、双客户端各五轮。每轮共 256 笔四字节覆写，20 轮共 5,120 笔。每轮写入均返回 4，末笔已确认收据通过盘面核对，普通工作负载的同盘重启内容及 EOF 校验全部通过。[原始样本](samples.csv) · [逐轮串口、收据及构建日志](serial-and-receipts.tar.gz) · [无探针吞吐对照](../formal-comparison/README.md)

| 架构 | 客户端 | WRITE 全段（毫秒） | 其中日志提交（毫秒） | ACK 全段（毫秒） | 其中日志提交（毫秒） | 日志提交占两段之和 | ACK 占两段之和 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RISC-V | 1 | 5.321 | 4.936 | 2.704 | 2.416 | 91.62% | 33.69% |
| RISC-V | 2 | 5.399 | 5.011 | 2.768 | 2.483 | 91.68% | 33.83% |
| LoongArch | 1 | 6.179 | 6.012 | 3.072 | 2.936 | 96.79% | 34.04% |
| LoongArch | 2 | 5.837 | 5.672 | 2.991 | 2.871 | 96.69% | 33.77% |

各时间列先按本轮总时长除以 256，再取五轮中位数。占比先用同轮两段累计值计算，再取中位数。各架构、客户端数组合的每轮都记录到 256 笔 WRITE 非空事务、768 个日志块，以及 256 笔 ACK 非空事务、256 个日志块。另一份独立核查使用上轮**未加内核探针**的两架构双客户端设备写记录。配对每次从非空日志头到清空日志头的实际写入，按其间超级块收据状态分类，每架构得到 256 笔三块 WRITE 事务和 256 笔单块 ACK 事务。[设备写记录](../formal-comparison/dual-receipts.tar.gz)

## 计时边界

WRITE 和 ACK 分别从客户端进入对应 `exchange` 到返回计时，包括等待服务、IPC、服务执行和回复。日志提交计时嵌套在这一区间，仅对非空独占事务，从 `commit()` 内开始写日志块前计到最后一次清空日志头写盘完成，其中包含同步设备 I/O 和调度等待。每 256 笔写才打印汇总，打印在两段计时之外。等待根盘写门发生在进入 WRITE 前，这项等待以及进程创建、退出均在表中分母之外。本表只测候选的正常写入，无法把上轮相对于主线的全部吞吐差额归因于 ACK 或磁盘。

RISC-V 用 `r_time()`，按本次 QEMU virt 的 10 MHz 时基换算。LoongArch 用 `rdtime.d`，按 QEMU 稳定计数器的 100 MHz 换算。开发镜像 ID 为 `sha256:cb8dcc0527b23f13dcd6532539cb8369340dc193bd3a83a24a2d09d26170bcc8`，QEMU 8.2.2，`cache=directsync`。[RISC-V 时基](https://github.com/qemu/qemu/blob/v8.2.2/include/hw/intc/riscv_aclint.h) · [LoongArch 稳定计数器](https://github.com/qemu/qemu/blob/v8.2.2/target/loongarch/constant_timer.c)

## 复跑

在 A 验收分支、可访问候选 Git 对象的开发容器中执行。测试脚本对临时导出的源码施加计时补丁，生产分支不含探针。[运行器](../../../write_benchmark/phase_profile.py) · [计时补丁](../../../write_benchmark/phase-probe.patch)

```sh
out=$(mktemp -d)
candidate=67aa833bea5551d8757eae360999a09fdb1058cf
for arch in riscv loongarch; do
  python3 tests/write_benchmark/phase_profile.py "$arch" "$out/$arch" --candidate "$candidate"
done
```

## 交接

A 在 PR #6 请求 B 先解决未决收据的保留，以及损坏收据的判定。待 B 给出修订提交后，先验原写者退出时别名能否接手、后续写是否会覆盖仍待确认的收据、无效记录能否保持未知，再复跑现有三个故障窗口。若后续优化日志提交，以上述正确性用例和无探针性能对照共同验收。[正式审阅记录](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/6#pullrequestreview-6242464696)
