# 北航原版与团队版本的同机对照

[跨重启收据实验](../evidence/proj7-ticket-recovery-1227/README.md)中，`ack_queue.py --tickets` 按两种确认宽度对照前后版本的普通写入。`ticket_cost.py` 在相同内核、应用与种子盘上另测显式预留、提交、领取和确认。`ticket_stability.py` 按每四轮比较两场，`ticket_timeout.py` 单独复查中断的 150 批和原盘诊断。自动写与主动保存业务身份的吞吐分开报告。

[交付版结果、复算与重跑步骤](../evidence/proj7-perf-current-1226/README.md) · [12 月 25 日数据](../evidence/proj7-perf-final-1225/README.md)

[双客户端 4 B 覆写专项](../evidence/proj7-ack-queue-1227/README.md)使用 `ack_queue.py` 分开测吞吐、写入延迟和排队。用 `verify_ack_queue.py` 复算两轮十配置实验，加 `--focus` 复算四配置补测。用 `check_ack_build.py` 直接比较默认内核和合写内核的装载内容。

以下保留早期版本的实验与命令。

[早期实测结果与原始记录](../evidence/proj7-buaa-compare/README.md) · [答辩图表](../../docs/proj7-defense/performance.html)

## 重跑

使用仓库 README 的开发容器，需有两个生产版本的 Git 历史、Python 3.12 和 taskset。不要同时运行其他 QEMU 测试。输出目录不能已存在。示例 CPU 集合是本次主机可用的逻辑处理器编号，在其他机器先查看当前可用集合，再整体替换，所有版本必须用同一集合。

```sh
set -eu
bash tests/check_env.sh
taskset -pc $$
git cat-file -e '41290d3^{commit}'
git cat-file -e '3f6103e^{commit}'
out=$(mktemp -d)
echo "$out"
for arch in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run.py "$arch" "$out/$arch"
done
python3 tests/baseline_compare/analyze.py "$out" > "$out/summary.csv"
```

只重新统计归档数据，可在仓库根目录运行以下命令。核验器要求每个架构每种负载均有 6 轮，每轮 3 个版本，执行顺序涵盖全部排列，同时检查镜像标识、冷热读 I/O 和收据。

```sh
python3 tests/baseline_compare/analyze.py tests/evidence/proj7-buaa-compare
```

## 复现 12 月 14 日的睡眠锁对照

[结果与原始记录](../evidence/proj7-a-hot-read/README.md) · [独立计数探针](probe.py)

这里把第三版从诊断内核换成保留收据的 `c9e1654`，前两版不变。先完成全部正式计时，再单独构建计数内核。`probe.py` 只用于这对源码，预热后统计第二遍 16 次读取，另启双端验证确有等待者返回。探针输出的时间不进入汇总。

```sh
set -eu
out=$(mktemp -d)
candidate=$(git rev-parse 'c9e1654^{commit}')
for arch in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run.py "$arch" "$out/$arch" --candidate "$candidate"
done
python3 tests/baseline_compare/analyze.py "$out" > "$out/summary.csv"
for arch in riscv loongarch; do
  python3 tests/baseline_compare/probe.py "$arch" "$candidate" "$out/probe-$arch"
done
```

`rate_change_pct` 始终以北航为基准，`vs_team_pct` 以优化前为基准。`wins_vs_team` 和 `min_pair_vs_team_pct` 按同轮配对，后者是六轮中最低的吞吐变化百分比。只核验归档可运行 `python3 tests/baseline_compare/analyze.py tests/evidence/proj7-a-hot-read`。

## 复现 12 月 14 日合并后主线对照

[完整数据、局限和优化建议](../evidence/proj7-a-main-perf-1214/README.md) · [离线答辩图表](../../docs/proj7-defense/performance-main.html)

复用上面的容器、CPU 集合和串行执行要求。`--hot-read-base` 将中间组固定为 `c9e1654`，候选为已通过集成验收的 `317eafe`。原有两份历史对照继续使用各自的原始参数。控制台单独比较 `41290d3`、`664d1c0` 和 `317eafe`。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
mkdir "$out/fs" "$out/uart"
for arch in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run.py "$arch" "$out/fs/$arch" --hot-read-base --candidate 317eafe
done
python3 tests/baseline_compare/analyze.py "$out/fs" > "$out/fs/summary.csv"
for arch in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/console.py "$arch" "$out/uart/$arch"
done
python3 tests/baseline_compare/analyze_console.py "$out/uart" > "$out/uart/summary.csv"
```

控制台使用北航用户库编译 `uartbench`，每轮每版独立开机，轮换三种写入长度。发送同样的 4,096 字节，宿主用单调时钟从发送放行换行计到收到最后的 `!`，每批核对回显、完整载荷、应用计数和提示符。应用在写循环前后读取 `uptime()`，只报告来宾 tick 差，不把它当作精确的单笔时延。`elapsed_vs_queued_pct` 为主线等各版本相对 `664d1c0` 的耗时变化，正值表示耗时增加。文件表中的 `rate_change_pct` 为相对北航的吞吐变化，正值表示更快。

## 公平性与适用范围

- **原版** buaa 从 `41290d31543e3e092c146d0bfd266f3ea16b30ce` 导出，**当前** team 从 `3f6103ec974b562ebd057bfb4dad7d65851c889f` 导出。采用各自的默认内核及其必需的架构选项，不向两版内核插入计时代码。服务 ELF 由团队内核内嵌。每个架构只有一份普通应用，使用原版用户库，磁盘上的 init、sh 也来自原版。
- **诊断** control 仅在临时导出的团队源码里改变两处普通文件分支条件。保留用户态块服务、读写准入、程序装载和 inode 优化，普通文件读写走内核 VFS。它不提供根盘新写入的持久收据，不作为交付版本或原版。与 team 对比包含整个文件服务路径及其协议差异，无法单独测出 IPC 往返耗时。两处改动见 [build](run.py)。
- 每个架构由原版在全新盘创建已分配数据文件，保存镜像与可执行文件 SHA-256。每组读测试、每个独立写负载都从这份盘复制并核对哈希和初始空收据，数据不跨版本或轮次复用。跨架构是不同指令集和设备模型，不做架构间快慢排名。
- 两版缓存同为 30 个 1 KiB 块，根盘 2,000 块。三核 QEMU，raw 磁盘，cache=directsync。RISC-V 用 128 MiB 和 virtio-mmio，LoongArch 用 1 GiB 和 virtio-pci。固定调度集合没有独占宿主核心。轮次依次走三个版本的六种全排列，轮换热读和写入用例顺序，冷读固定在每次读测试启动后第一项。
- 每次由应用建立工作进程、打开写文件或预热读文件，全部就绪后输出 READY。宿主用单调时钟测量发出启动换行至接收完成字符 !。计入串口握手、管道放行和工作进程回收。读包含逐次打开、读取、首尾字节检查、EOF 和关闭，写包含数据构造及关闭。启动、构建、预热、QMP 查询、事后检查和重启不计时。QMP 在开始前及完成后各采样一次，应用等第二次换行才开展事后读回。
- 相关速率为成功负载字节或次数除以该轮主机耗时。先算每轮速率，再取六轮中位数。变化百分比为两组中位数之比减一。双客户端为合计值。us_per_call 是整段用时除以数据调用数，含上述固定成本，双端并行时也不能解释为单请求延迟。没有测逐请求 P95 或 P99。设备累计时间可能重叠，不能与宿主耗时直接相减分拆成本。

## 负载与核验

| 负载 | 每个样本的工作量 | 验证 |
| --- | --- | --- |
| 冷读 | 新启动后单客户端以 1 KiB 顺序读 128 KiB 一遍 | 独立文件，QMP 实际读量至少 128 KiB，完成后重新逐字节校验。冷指来宾文件数据，不代表物理磁盘断电冷启动 |
| 热读 | 16 KiB 文件，单端每次 512 B 或 1 KiB，双端每次 1 KiB。共 128 遍即 2 MiB | 两端读同一文件，各自打开，双端各 64 遍。预热逐字节核对，计时期间设备读写均为零 |
| 四字节覆写 | 单端 256 笔，双端各写独立文件 128 笔，共 1 KiB | 文件预分配，重启核对两个文件共 128 KiB，含未修改区域及 EOF |
| 整块覆写 | 单端连续 64 笔，每笔 1 KiB，共 64 KiB | 同一重启检查。总字节量与小写不同，不能解释为同一任务的直接加速比 |

写入后解析根盘收据，原版和诊断版必须为空，当前版要求末笔 ACK 状态、序号、偏移、长度和返回值匹配，重启读回不得修改收据。末笔收据与文件校验不能替代逐笔事务跟踪，恢复正确性另见 [总集成](../integration/README.md)。

## 用户态 printf 的同盘对照

在仓库根目录的开发容器内运行。需要 `cb571d2` 和 `a90d30d` 的 Git 对象。先完成其他 QEMU 回归，再按机器可用的逻辑 CPU 调整两端相同的集合。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
gcc -O2 -Wall -Werror -ffreestanding -Isrc tests/baseline_compare/printf_test.c -o "$out/unit"
timeout 5 "$out/unit"
for arch in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/printf_compare.py "$arch" "$out/$arch"
done
python3 tests/baseline_compare/analyze_printf.py "$out" > "$out/summary.csv"
cat "$out/summary.csv"
```

宿主单测直接编译当前检出的 `src/user/printf.c`，用模拟写入覆盖长度 0–97、每次只收 3 字节、返回 0、返回 −1、后续调用恢复和混合格式。旧版会在两字节字符串的调用次数断言处失败。

来宾测试固定 `a90d30d` 内核，用同一份 `fmtnew.o` 分别链接旧版 `cb571d2` 和新版格式化对象。每轮每版从同一份盘的独立副本启动，奇偶轮交换先后顺序。每批用 `printf("%s", …)` 打印 4,096 字节，单次长度取 1、64、4,096 字节，六轮遍历长度的全部排列。每轮另在新版验证无换行提示符、输入、管道和普通文件重开，检查 67 字节输出中的 NUL、末字节和 EOF。

宿主按单调时钟从发出放行换行计至收到末字节 `!`，不含启动与装载。`saved_pct` 为 1 减去新版和旧版耗时中位数之比，再乘 100。负值表示变慢。`guest_ticks` 只是来宾粗粒度计时。复算脚本按轮次核对从 shell 提示符开始的完整串口和 tick 值，宿主纳秒数来自原始 CSV。

## 根盘日志合并写与分段计时

在仓库根目录的开发容器执行。需要 `41290d3`、`be807a4`、`a866c47` 的 Git 对象。每次只运行一个 QEMU，保持宿主 CPU 集合不变。正式测试只比较未插桩版本。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run.py "$a" "$out/fs/$a" --redo-base --candidate a866c47
done
python3 tests/baseline_compare/analyze.py "$out/fs" > "$out/fs/summary.csv"

for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/write_phases.py "$a" be807a4 "$out/base/$a"
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/write_phases.py "$a" a866c47 "$out/paired/$a"
done
python3 tests/baseline_compare/analyze_phases.py "$out" > "$out/phase-summary.csv"
```

`--redo-base` 使用北航、合并写之前、合并写之后三版。对根盘四字节覆写，复算要求每笔写入字节数都是 10 KiB，设备操作分别为旧版 10 次、新版 9 次。保留各版每批的末笔收据、两份文件的重启读回和 EOF 检查。北航无需团队收据。

分段计时只在临时内核中插入探针。仅有 256 笔四字节写入的专用镜像中，进入写门前后和请求完成后分别取时，早期日志合并实验分别在 WRITE 和 ACK 的 `end_op()` 前后取时。当前候选的 ACK 在结束事务前直接写收据块，普通与详细模式都从开始独占事务前计至 `end_op()` 返回。WRITE 仍只计 `end_op()`。只在最后一笔采样结束后输出一行。`build.json` 记录插桩前的构建，`probe.sha256` 记录实际运行的插桩内核。每次独立启动，三轮轮换单双端顺序。`wait` 指等待写门，`held` 指取得写门至文件请求返回。`other` 含 IPC、复制、准入和提交以外的处理。计数器来自 RISC-V time 和 LoongArch rdtime.d，按架构分别计算，不跨架构比较原始刻度。每轮先算每笔均值和相对 held 比例，再取三轮中位数。等待者和持有者可同时存在，所以不能把 wait 加到 held 中解释吞吐。

[实测、失败记录与复核](../evidence/proj7-a-redo-pair-1214/README.md)

## IPC 端点布局与接收扫描

先比较四种临时布局，再测生产版本。使用同一个开发容器，确保保存了 `41290d3`、`be807a4`、`43846a9`、`c03dd2e` 和 `b5890c7` 的 Git 历史。按本页开头说明选择可用 CPU，所有测试串行运行。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
cpus=4,6,8,10,12,14
taskset -c "$cpus" python3 tests/baseline_compare/layout_probe.py "$out/probe"
for pair in split:c03dd2e fs:b5890c7; do
  folder="$out/${pair%:*}"
  for a in riscv loongarch; do
    taskset -c "$cpus" python3 tests/baseline_compare/run.py "$a" "$folder/$a" --layout-base --candidate "${pair#*:}"
  done
  python3 tests/baseline_compare/analyze.py "$folder" > "$folder/summary.csv"
done
taskset -c "$cpus" python3 tests/baseline_compare/layout_probe.py "$out/scan" --scan c03dd2e b5890c7
```

- `probe` 只改 `43846a9` 临时内核。`inline` 和 `split` 代表端点内嵌数据或单独存放，后缀 1、2 表示每个进程预留的 KiB 数。四版均通过指针取数据，四轮轮换，每版各占一次每个顺位。`build.json` 记录改动前的内核，实际内核哈希见 `variants.json`。
- `--layout-base` 仍由北航构建测试程序和初始盘。计时对象是 `unpaired`（合并写前）、`team`（`43846a9`）和 `candidate`。每个负载六轮覆盖全部排列。`rate_change_pct` 对比合并写前，`vs_team_pct` 对比上次主线。每组写均检查收据、重启内容和 EOF。复算还要求每笔设备写为 10、9、9 次且写量均为 10 KiB。
- `scan` 在每种架构上交替两版的先后顺序，共八轮。`team` 为仅分离缓冲的版本，`candidate` 另缩短接收扫描。只读实验按架构、模式、块长、客户端数和版本分组，逐条计算 `calls × chunk × 10⁹ ÷ host_ns ÷ 2²⁰` 后取中位数，单位为 MiB/s。[本次数据与边界](../evidence/proj7-a-ipc-layout-1214/README.md)

## 独立 ACK 的块写开销

需要北航 `41290d3`、上版 `a15bec4` 和候选 `209eadb` 的历史。沿用本页开头的开发容器和 CPU 选择方法。同机串行跑，性能组与分段探针分开，结果保存在新建的 `$out` 下。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
cpus=4,6,8,10,12,14
for pair in old:a15bec4 new:209eadb; do
  for a in riscv loongarch; do
    taskset -c "$cpus" python3 tests/baseline_compare/write_phases.py "$a" "${pair#*:}" "$out/${pair%:*}/$a" --ack-detail
  done
done
for a in riscv loongarch; do
  taskset -c "$cpus" python3 tests/baseline_compare/run.py "$a" "$out/fs/$a" --ack-base --candidate 209eadb
done
python3 tests/baseline_compare/analyze.py "$out/fs" > "$out/fs/summary.csv"
python3 tests/baseline_compare/analyze_phases.py "$out" > "$out/phase-summary.csv"
taskset -c "$cpus" python3 tests/baseline_compare/layout_probe.py "$out/read" --scan a15bec4 209eadb
```

`--ack-base` 比较北航、上版和本版。每架构三版共用一个应用和初始盘。`vs_team_pct` 的分母为上版，`rate_change_pct` 的分母为北航。上版每笔写要求 9 次设备写、10 KiB，本版要求 6 次、7 KiB。`--scan` 仅复测读取，按前节算法计算。

`--ack-detail` 记录嵌套区间。`rpc` 是 ACK 的 `kipc_guarded` 往返，`resolve` 是服务端从调用 `resolve_write` 至再次取得请求锁，`ack` 从进入独占事务之前计至 `end_op` 返回，`io` 是这段中块写 `hal_disk_rw` 的累计耗时。`rpc - resolve` 包含调度、收发和服务入口等成本。`write` 仍只测原始 WRITE 的 `end_op`。各层不可相加。早期日志合并实验使用当时的计时程序，ACK 仅测 `end_op`。`5489b76` 版详细探针在 `brelse` 后、`end_op` 前结束 ACK 计时，单独保留其数据。[实测与归档](../evidence/proj7-a-ack-1214/README.md)

### 统一候选的两种计时模式

先按[同机三版本步骤](../evidence/proj7-perf-current-1226/README.md#同机重跑)运行带 `--save-seed` 的根盘对照，生成 `$d/root/{riscv,loongarch}`，记下原来的 `rev`。每次创建 ext2 时会写入新的 UUID 等信息，计时探针须复用保存的 `seed.img.xz`。在同一容器、同一 `TMPDIR` 与相同 CPU 集合继续串行运行。调试信息包含完整构建路径，`--reference` 从本机上轮串口中读取临时目录名，仅当该目录位于当前临时目录下且尚不存在时才新建。正式跑分与计时程序互相独立。

```sh
set -eu
for a in riscv loongarch; do
  taskset -c "$mask" python3 tests/baseline_compare/write_phases.py "$a" "$rev" "$d/basic/$a" --reference "$d/root/$a"
  taskset -c "$mask" python3 tests/baseline_compare/write_phases.py "$a" "$rev" "$d/detail/$a" --reference "$d/root/$a" --ack-detail
done
python3 tests/baseline_compare/analyze_phases.py "$d" --candidate "$rev"
```

核验器要求同一架构的候选、CPU 集合、来宾程序、插桩前的内核和初始盘一致，并逐条比较 24 个样本的计时、末笔收据和冷启动复读。详细模式每批须看到 256 次 ACK 写入。两种探针开销不同，正式吞吐只取未插桩的根盘实验。

## 根盘读取与双写者排队

从包含 `41290d3`、`a15bec4`、`c0db93b`、`bba654e` 和 `2d80a00` 的仓库根目录运行。沿用上文容器、CPU 选择和空闲主机要求。每次用新目录，启动失败保留该批输出，重跑整个架构。下列命令分开采集吞吐与计数。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
cpus=4,6,8,10,12,14
suite=tests/baseline_compare
taskset -c "$cpus" python3 "$suite/read_diagnosis.py" "$out/diag"
taskset -c "$cpus" python3 "$suite/read_steps.py" "$out/steps"
for a in riscv loongarch; do
  taskset -c "$cpus" python3 "$suite/run.py" "$a" "$out/fs/$a" --gate-base --candidate 2d80a00
done
for a in loongarch riscv; do
  for pair in old:c0db93b new:2d80a00; do
    taskset -c "$cpus" python3 "$suite/write_phases.py" "$a" "${pair#*:}" "$out/${pair%:*}/$a" --ack-detail
  done
done
python3 "$suite/analyze.py" "$out/fs" > "$out/fs/summary.csv"
python3 "$suite/analyze_phases.py" "$out" > "$out/phase-summary.csv"
taskset -c "$cpus" python3 "$suite/read_steps.py" "$out/counts" --counts
taskset -c "$cpus" python3 "$suite/buaa_commits.py" "$out/batches"
```

`diag` 在 LoongArch 上交错测四个内核。`steps` 在每个架构比较上版、仅改唤醒和两项全开。两组均按 `calls × chunk × 10⁹ / host_ns / 2²⁰` 逐样本换算 MiB/s，按架构、负载和版本取中位数。`--gate-base` 的上版和本版每笔写均要求 6 次设备写和 7 KiB，北航无收据。`--counts` 只看首趟计时热读，`buaa_commits.py` 只在临时北航内核中统计提交与日志块数量，复核 QMP 设备写和重启内容。两种探针都不用于吞吐排名。

宿主测试直接编译当前检出的内核实现。要复现本次结果，先确认 `git diff 2d80a00 -- src` 为空。

```sh
cc -std=gnu11 -O2 -fno-builtin -ffunction-sections -fdata-sections -Wl,--gc-sections -o /tmp/root-gate tests/service/root_gate_test.c
/tmp/root-gate
cc -O2 -fstrict-aliasing -fno-builtin -ffunction-sections -Dmemmove=kernel_move -c src/kernel/string.c -o /tmp/string.o
cc -O2 -fno-builtin -Wl,--gc-sections tests/service/memmove_test.c /tmp/string.o -o /tmp/move
/tmp/move
```

[本轮数据和复核方法](../evidence/proj7-a-read-gate-1214/README.md)
