# A · 等待写者排队与 exec 交叉验收

2026-12-13，基线 [bd070f8](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/bd070f8183c527169dcca441bdce1ce3af007930) 已合入 #16。候选 [255851c](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/255851c27c103e9c40db7b612eb425c13ceba090) 只改 `src/kernel/file.c` 的写者准入顺序，src 树为 `a28d23efcfb73b049dc1230a70acc737340548d8`。只有取得票号的写者之间按序，不承诺读者等待上限，也没有增加并行写事务数。

[合入主线 8a4d710](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/8a4d710a27fc0755a699429464ae21424f649a61) 后，src 与 tests 两棵树均与候选一致。重新从合并提交构建，双架构各 7 行 ELF 表和各 42 行普通文件表与候选逐字节一致。三个写者与 exec 交叉场景再次通过 10/10。[合入后复跑串口与表格](merged.tar.gz)

## 正确性

- 两架构各 5 轮，每轮双客户端共 256 次四字节覆写。记录到达和获准序号，旧版 [RISC-V](pre-gate-riscv.csv) 有 6 笔被超越，[LoongArch](pre-gate-loongarch.csv) 有 5 笔，单笔最多落后 127 位。候选 [RISC-V](fifo-gate-riscv.csv) 和 [LoongArch](fifo-gate-loongarch.csv) 合计 2,560 笔全部按序。另取每架构 256 笔，逐项核对两个文件的 512 条提交和确认记录。
- 三个写者共享偏移，取消中间等待者，两端各 5 轮。另做 10 轮带 exec 的交叉场景，测试屏障只控制进入时机。第四个子进程在三个票号未释放时执行 /echo，必须被正常唤醒，首尾写入成功，中间子进程退出状态 -1，别名按偏移 8 读到 ijkl，同盘重启核对 NEXTNEXTijkl。原版排队脚本默认场景也在 cecd2b7 上双端复跑。
- 每架构独立构建并执行 20 轮 [exec 专项](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/255851c27c103e9c40db7b612eb425c13ceba090/tests/exec_route)，每轮覆盖三个后端，120 次在段接收后回复前退出，全部重收原请求并输出正确。首轮见 [RISC-V](exec-riscv.csv) 和 [LoongArch](exec-loongarch.csv)，其余 19 轮在归档的 fifo-repeat 目录。普通文件两张 42 行表与 #16 一致，[RISC-V](files-riscv.csv) · [LoongArch](files-loongarch.csv)。
- 22/22 组、两端块服务、完整用户测试各 69/69。按 tests/run_all.sh 目标拆分独立目录运行，未以单条 make verify-all 计时。另跑 A 专项，服务、IPC、启动门和每架构 20 轮代理测试均通过。文件和块服务联合换代、原写者交接、延迟完成、ext2 覆写通过。

## 性能

同一台宿主机、开发容器、三核 QEMU、directsync，固定可调度 CPU 为 4、6、8、10、12、14。只限制可用 CPU 集合，不代表逐线程独占核心。每次 256 笔已有块四字节覆写，按主机计时计算总吞吐。每个样本验证末笔正式收据，重启同一张盘检查内容。表中差异是两列中位数之比，未宣称有统计显著性。

| 架构 | 客户端 | 主线 次/秒 | 候选 次/秒 | 变化 | 候选更快 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [RISC-V](fifo-perf-riscv.csv) | 1 | 138.60 | 139.11 | +0.37% | 4/5 |
| [RISC-V](fifo-perf-riscv.csv) | 2 | 138.15 | 140.83 | +1.94% | 4/5 |
| [LoongArch](fifo-perf-loongarch.csv) | 1 | 120.54 | 124.50 | +3.29% | 3/5 |
| [LoongArch](fifo-perf-loongarch.csv) | 2 | 118.27 | 122.44 | +3.53% | 5/5 |

[早先未固定调度的对照](../proj7-a-writer-fifo/README.md) 曾见 RISC-V 单客户端降幅 10.2%。另用 QMP 交替测 10 对，相邻两轮交换先后。固定 CPU 集合后，[旧版 7141cc4 对 cecd2b7](qmp.csv) 从 138.2 到 135.2 次/秒，候选 8 对较慢。[合入 exec 后的主线对当前候选](qmp2.csv) 从 136.0 到 138.0 次/秒，候选 4 对较慢。每个样本 QEMU 记录 2,560 次块写，共 2,621,440 字节。两批设备累计写入时长中位数分别为 534.8 / 549.4 毫秒、526.1 / 502.5 毫秒。它与主机耗时可能重叠，不能直接相减归因。保留负结果，接受改动的依据为按序放行和恢复正确性。

## 复现与核验

在主线对应候选上运行 `make verify-all`，再分别运行 `bash tests/verify_a.sh riscv 20`、`bash tests/verify_a.sh loongarch 20` 和 tests/exec_route/README.md 的命令。专项每轮使用新目录。以下命令在 a-fs-write-acceptance 分支、包含两端提交的完整仓库中运行，CPU 列表须在本机可用，计时期间避免其他测试负载。

```sh
for arch in riscv loongarch; do
  python3 tests/write_benchmark/gate_profile.py "$arch" bd070f8 "/tmp/pre-$arch"
  python3 tests/write_benchmark/gate_profile.py "$arch" 255851c "/tmp/gate-$arch" --require-fifo
  python3 tests/write_handoff/queue.py "$arch" 255851c "/tmp/queue-$arch" --with-exec
  python3 tests/write_benchmark/audit_stream.py "$arch" "/tmp/stream-$arch" --candidate 255851c
  taskset -c 4,6,8,10,12,14 python3 tests/write_benchmark/compare.py "$arch" "/tmp/perf-$arch" --main bd070f8 --candidate 255851c --main-receipt
done
taskset -c 4,6,8,10,12,14 python3 tests/write_benchmark/qmp_compare.py riscv bd070f8 255851c /tmp/qmp
```

解压 [原始串口、样本、收据与核验脚本](serial.tar.gz) 到空目录，执行 `python3 verifyreg.py fifo-`、`python3 extra.py`、`python3 stats.py qmp qmp2` 和 `python3 perf.py`。对照脚本的 main、B 两列对应基线和候选。归档保留逐轮串口及选择的设备记录，未提交磁盘镜像。

AI 协作记录：按“继续推进我A的全部进度”，Codex 追加 QMP 计时和排队交叉测试，实跑并检查两种架构的串口、回归、收据和共享偏移。
