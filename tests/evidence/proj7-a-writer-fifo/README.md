# 写者排队与双客户端验收

对照为 [7141cc4](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/7141cc4dc4b0780b395c2e941d2fd4f7f35fa0be)，候选为 [cecd2b7](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/cecd2b74e94077c2f7105ac7cdd1338fd9092e23)。日志中临时组合版本 `94d5c05` 和试验版本 `17f32d5` 分别与这两个提交的完整 Git 树相同，已经用 `git rev-parse` 对照。CSV 中沿用旧工具的 `main` 和 `B` 两个版本标签，分别对应对照和 A 的排队改动。

## 同机四字节覆写

两次全量回归结束后，在同一宿主机用项目开发容器、三核 QEMU、`cache=directsync` 单独跑对照。普通内核无计时探针。每轮 256 次覆写，双客户端各写独立文件 128 次。宿主单调时钟从发出负载命令到应用返回 shell，不含建文件与重启。第一批 RISC-V 单客户端出现低值，再反转架构及每对版本的顺序补测 5 轮，全部保留。合计 80 个样本、20,480 次覆写，逐轮校验末笔已确认收据、同盘重启、未写区域和 EOF。

每格给出每秒成功总写入次数的 10 轮中位数及最小值至最大值。百分比使用未舍入中位数计算。两个分批变化各取 5 轮。[80 行样本](samples.csv) · [收据、串口和时间戳](throughput.tar.gz)

| 架构 | 客户端 | 原写门 | 排队写门 | 中位数变化 | 第一批变化 | 反序批变化 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| RISC-V | 1 | 136.4（115.5–141.8） | 122.5（79.4–135.7） | -10.2% | -8.9% | -2.4% |
| RISC-V | 2 | 135.1（117.5–137.7） | 135.0（122.4–138.4） | -0.1% | -1.8% | +0.8% |
| LoongArch | 1 | 126.8（116.2–135.1） | 126.6（108.1–138.0） | -0.2% | +0.7% | +0.2% |
| LoongArch | 2 | 123.8（117.0–134.0） | 122.5（118.3–128.0） | -1.0% | -4.6% | +3.1% |

**结论**　暂缓合入 [#15](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/15)。两架构双客户端总吞吐的中位数分别变化 -0.1% 和 -1.0%。RISC-V 单客户端无探针的 10 对样本中，候选每次都较慢。先逐对算差再取中位数得到 -4.1%，与上表两组中位数之比 -10.2% 是两个统计量。单看本批数据无法区分调度、宿主 I/O 波动与内核构建差异的影响。

## 单客户端追加计时

对同一对生产提交，在临时内核同时加写门和日志探针。RISC-V 顺序交替跑五轮，逐轮核对 256 对 WRITE 和 ACK 及重启后的数据。表中为每轮计数除以 256 再取五轮中位数，按 QEMU virt 10 MHz 时基换算。等待从拿到写门内部自旋锁后计起，持有区间在释放前截止。没有覆盖获取自旋锁前、唤醒等待进程及返回用户态的时间。串口汇总在最后一次退出写门后输出，不能将带探针的宿主总用时直接与普通内核比较。

| 版本 | 获准前等待（微秒） | 持有写门（毫秒） | 其中日志提交（毫秒） | 日志提交占比 |
| --- | ---: | ---: | ---: | ---: |
| 原写门 | 0.859 | 7.061 | 6.350 | 89.65% |
| 按序放行 | 0.682 | 6.991 | 6.263 | 89.58% |

带探针的持有时间未复现普通内核的吞吐下降。下一步固定 CPU 调度条件，以不改内核布局的方式记录宿主块请求延迟和整笔系统调用耗时，再判断是否需要修改无竞争路径。复跑命令为 `python3 tests/evidence/proj7-a-writer-fifo/single.py 7141cc4 cecd2b7 /tmp/gate-single`。[计数与收据](single.csv) · [诊断串口](single.tar.gz)

## 发现与改动

在两个客户端各对独立文件原地写入 128 次的实验中，原来的写者释放写门后可以立即重新进入，甚至在另一个写者醒来前连续完成剩余请求。改动在原自旋锁内为写者分配递增序号。只有轮到该序号且现有读者已退出时才能获得写门。释放时推进当前序号并唤醒等待者。没有改变收据、IPC、数据提交顺序或 ACK。

写门仍然串行，改动只保证已排队写者间的先后顺序。提交交替是本次负载的观测结果。读者延续原有写优先规则，持续写流量下读者等待的上界仍未验证。

## 独立核验

| 双架构各五轮，每轮 256 笔 | 原写门 | 按序放行 |
| --- | ---: | ---: |
| 每轮同一客户端连续提交的最长笔数 | 128 | 1 |
| 单次排队被后来者超过的最大次数 | 127 | 0 |
| RISC-V 授予次序与到达次序不符 | 761 / 1280 | 0 / 1280 |
| LoongArch 授予次序与到达次序不符 | 640 / 1280 | 0 / 1280 |

- 设备实验使用普通内核和 QEMU blklogwrites，逐笔匹配两个文件的 128 对提交及确认收据。每版两架构合计 2,560 笔写。每轮重启核验处理后内容和未写区域。
- 另用测试内核在写门锁内记录到达、授予和释放时间，持锁期间不打印样本。剔除准备文件的 4 次写门操作。每轮校验两个不同进程各 128 笔，编号无重复，持有区间不重叠。原版每轮最大越序 120–127，候选为 0。记录与全量回归并行采集，仅用于验证顺序。每轮数据和设备实验属于分开的启动。
- [逐轮统计](fairness.csv) · [门内记录](gate.txt) · [设备核对](dual.txt) · [原始计时、串口与收据](gate-and-receipts.tar.gz)

## 取消与故障恢复

同一打开文件由三个子进程共享。测试内核在第一位写者持有序号时等待另两位排队，在第二位进入文件写入口前终止它。第一、第三位各成功写入四字节，第二位退出状态 -1，父进程通过别名从偏移 8 读出 `ijkl` 和 EOF。普通内核从同盘冷启动读回 `NEXTNEXTijkl`。RISC-V、LoongArch 各 5/5 轮。[取消结果](queue.txt)

组合与排队版本均在双架构通过原写者退出与迟到完成、文件服务三个故障窗口和宿主收据校验。排队版本另复跑三后端、ext2 专项和根盘块服务切换。[文件故障](windows.txt) · [三后端和块故障](fifo-combined.txt) · [恢复串口](recovery.tar.gz) · [完整回归](full-regression.txt) · [全量回归原件](full-regression.tar.gz)

## 复跑

开发容器内，从带本次工具的 `a-fs-write-acceptance` 检出执行。需抓取两个生产提交。使用全新的输出目录。单独运行吞吐命令，避免与回归或带探针实验同时运行。

```sh
set -e
base=7141cc4
fifo=cecd2b7
for arch in riscv loongarch; do
  python3 tests/write_benchmark/compare.py "$arch" "/tmp/perf-$arch" --main "$base" --candidate "$fifo" --main-receipt
  python3 tests/write_benchmark/gate_profile.py "$arch" "$base" "/tmp/base-$arch"
  python3 tests/write_benchmark/gate_profile.py "$arch" "$fifo" "/tmp/fifo-$arch" --require-fifo
  python3 tests/write_handoff/queue.py "$arch" "$fifo" "/tmp/queue-$arch"
  for ref in "$base" "$fifo"; do
    python3 tests/write_handoff/run.py "$arch" "$ref" "/tmp/owner-$ref-$arch"
    for round in 1 2 3 4 5; do
      python3 tests/write_benchmark/audit_stream.py "$arch" "/tmp/stream-$ref-$arch-$round" --candidate "$ref"
    done
  done
done
```

第二批仅在临时工具副本中把 `compare.py` 控制先后顺序的条件 `if args.arch == "loongarch":` 换成 `if args.arch == "riscv":`，先测 LoongArch 再测 RISC-V，输出用不同目录。每一对样本的版本顺序与第一批相反。

按[三窗口说明](../proj7-a-main-joint/README.md)在独立工具副本复跑服务退出用例。补丁和判定器取自本轮基线，分别测两个生产提交。组合脚本见[三项联合验收](../proj7-a-dec13/README.md)。每版全量回归均从干净导出执行 `make verify-all`。

本轮 A 使用 OpenAI Codex（GPT-6）根据“检查项目进度，继续推进”分析旧收据顺序，设计排队改动，增加两种探针并独立核对未加探针的设备写记录。未改写队友分支。
