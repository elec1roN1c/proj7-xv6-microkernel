# xv6 已有块覆写的 inode 日志试验

2026-12-12，比较 #9 合并后主线 `725e624ddf39ccf2c1bcabb9aac2f894f7daba27` 和独立分支 `a-inode-log-trial` 上的 `b00b14db98b540ec0ffec4a3639aff128fcdc175`。试验分支只改动 `src/kernel/fs.c`。主线仍使用原写入逻辑。

## 同机吞吐

每秒成功的四字节覆写次数。每格为五轮中位数，括号内为最小值和最大值。增幅按未舍入的中位数计算。每轮每版本共 256 笔，两个客户端各写一半，分别写入自己的预分配文件。20 组配对共 10,240 笔写，40 次末笔 ACK 收据校验、同盘重启、内容与 EOF 验证全部通过。[原始样本](samples.csv) · [逐轮来宾串口、收据和时间](paired.tar.gz)

| 架构 | 客户端 | 主线 | 试验 | 中位数增幅 | 同轮领先 |
| --- | ---: | ---: | ---: | ---: | ---: |
| RISC-V | 1 | 120.7（118.5–121.0） | 142.6（139.2–145.7） | +18.2% | 5/5 |
| RISC-V | 2 | 119.7（119.2–123.9） | 142.3（138.6–149.3） | +18.9% | 5/5 |
| LoongArch | 1 | 98.3（96.1–113.2） | 117.0（113.8–132.8） | +19.0% | 5/5 |
| LoongArch | 2 | 97.7（95.2–114.2） | 116.2（113.4–119.2） | +18.9% | 5/5 |

两次全量回归都结束后，于北京时间 11:00:43 启动性能对照。每轮轮换版本先后顺序与客户端数顺序。采用开发容器内三核 QEMU、`cache=directsync`。不加内核计时探针，用 256 除以宿主单调时钟测得的工作负载命令往返秒数，文件准备与同盘重启均在区间外。两客户端总吞吐仍接近单客户端，原来的根盘写门和单收据槽仍串行处理请求。

两版 `make verify-all` 均为 22/22 套件，双架构块服务测试通过，完整 usertests 各 69/69。[主线回归](../proj7-a-ext2-integration/full-regression.txt) · [试验分支回归](full-regression.txt) · [试验分支原始串口](full-regression.tar.gz)

## 为什么会少两次写

主线在 `writei` 返回前调用 `iupdate`。即使已有块上的四字节覆写没有改变元数据，原逻辑也会把 inode 所在的整块送入日志。[试验改动](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/b00b14db98b540ec0ffec4a3639aff128fcdc175) 在持有缓冲区锁时保存原磁盘 inode，写入字段后比较完整的 64 字节，只有内容发生变化才调用 `log_write`。比较包含地址数组，保留文件长度不变但分配了新块的情形。每次比较需要额外的结构体快照及比较开销。没有改动服务协议、收据、写门或日志提交顺序。

| 单次覆写 | 主线 | 试验分支 |
| --- | ---: | ---: |
| WRITE 非空事务所含块数 | 3（数据、inode、收据） | 2（数据、收据） |
| WRITE 写日志、提交头、安装到目标块、清头 | 8 | 6 |
| ACK 收据事务 | 4 | 4 |
| 合计 1 KiB 块写 | 12 | 10 |

通过 QEMU 的 blklogwrites 记录独立检查双客户端负载。每版每架构 256 次写入，各有 256 条已提交收据和 256 条已确认收据。主线 3,072 次块写，试验版 2,560 次，减少 16.7%。计算只含该负载，不含准备文件、重启或无数据的 flush。逐事务校验发布的目标块、日志与安装内容、原请求及 ACK。主线每次重写的整块 inode 表均与已知上一版逐字节一致。[设备核验](tx.txt) · [故意改坏数据、日志头、ACK 和 inode 的拒绝记录](tx-negative.txt) · [核验程序](check_journal.py)

[分段计时](phase.csv) 另用测试内核，每组五轮。主线的独占日志提交占 WRITE 与 ACK 两段累计时间的 91.8%–96.9%，ACK 占 33.4%–33.7%。试验版的 ACK 仍独立提交，占比约 40%。均按同轮比值取中位数。计时含设备等待与调度，不含进入 WRITE 前等写门的时间。这组采集与全量回归并行，只用于定位和计数，吞吐对照单独运行。

## 覆盖范围和风险

- 两个版本在双架构分别通过原写者退出、迟到完成、别名偏移、同盘重启和文件服务三个窗口的切断盘面审计。每版每架构另有一次无故障对照和三个块服务换代窗口。实际观察到提交前退出后别名从偏移 4 追加，提交后或 ACK 后退出从偏移 8 追加。[文件服务窗口](windows.txt) · [交接与收据](audit.txt) · [串口、路由表、分段样本原件和设备写记录](recovery-and-receipts.tar.gz)
- 试验修改作用于 xv6 的公共 `iupdate`，包括目录。两架构的路由表都显示，创建从 8 写降到 6 写，随后的空文件首写从 2 读 8 写变为 3 读 8 写，多读一次日志块 5。应用结果与文件服务请求不变。吞吐结论只适用于已分配块上的四字节覆写，不外推到创建、大文件、跨块写或挂载后端。
- 这项改动优化的是内核日志开销，不能算作新的用户态文件服务能力。合入前应复审公共 inode 更新点以及栈开销。需要继续保持 ACK 的持久化保证。

## 复验

在项目开发容器内使用含 `a-fs-write-acceptance` 本次测试工具的检出。先抓取主线及 `a-inode-log-trial`，确保两个提交可用。每次使用新目录。吞吐对照在无其他回归任务时单独运行。CSV 的 `main` 与 `B` 是工具沿用的对照和候选列名，本次候选由 A 实现。两组都强制校验收据。

```sh
set -e
for arch in riscv loongarch; do
  python3 tests/write_benchmark/compare.py "$arch" "/tmp/paired-$arch" \
    --main 725e624 --candidate b00b14d --main-receipt
  for ref in 725e624 b00b14d; do
    python3 tests/write_benchmark/audit_stream.py "$arch" "/tmp/receipt-$ref-$arch" --candidate "$ref"
    python3 tests/write_benchmark/phase_profile.py "$arch" "/tmp/phase-$ref-$arch" --candidate "$ref"
    python3 tests/write_handoff/run.py "$arch" "$ref" "/tmp/owner-$ref-$arch"
    python3 tests/file_block_handoff/run.py "$arch" "$ref" "/tmp/joint-$ref-$arch"
  done
done
python3 tests/evidence/proj7-a-inode-log-trial/check_journal.py /tmp/receipt-*/writes.bin.gz
```

文件服务故障测试沿用[三窗口复跑步骤](../proj7-a-main-joint/README.md)，将补丁、判定器的来源替换为 `725e624`，分别使用上面两个候选提交。两次全量回归分别在对应提交的干净导出上执行 `make verify-all`。

本轮由 A 使用 OpenAI Codex（GPT-6）完成试验、计时工具适配及设备日志核对。第一次启动试验路由测试时，临时检出还没有该提交对象，未启动来宾。抓取后两端从新目录复跑。故障注入自检按日志头记录的条目数定位，忽略宿主文件末尾对齐填充。
