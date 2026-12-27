# 普通内核跨重启双收据验证

**要验证的问题**　两次写入已经产生结果，但应用或文件服务没能一起收到回复。机器从同一块盘启动后，应用能否分别查回两笔结果，先释放任意一槽，并且不把旧确认用在新写入上？

- [应用演示和接口约定](../../../docs/proj7-request-recovery.md) · [内核实现](../../../src/kernel/fswrite.c) · [应用检查](../../integration/ticketcheck.c) · [故障采集](../../integration/ticket_cases.py)
- 生产版本 [`88ee6b1`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/88ee6b1fa75fe6f622a7aea90a719f253a95de87)，`src` 树 `eb80c7ab7acc5bd522c1e9f2532d0999263c75bb`。上版 [`e5afa35`](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/e5afa351acf58fb78ecb63f2f673886a4b832403)，`src` 树 `3fb5da21d3c6694f6d0bf45bff9da9b78d7c85fd`。两者都由不可变提交导出。
- 首批公开接口与两场性能采集脚本固定到 [`c90d6fe`](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/c90d6fe0a8bb40f16852f43cd8e2344b08383454/tests)。默认、整块和三扇区的总回归与原配对测试沿用现有脚本。脚本与文档更新未改变生产树。新功能只在双槽构建启用，原比赛交付版仍独立。

## 正确性结论与证据

| 验证 | 观测 | 解包后的定位 |
| --- | --- | --- |
| 跨启动编号复用 | 旧版四组均依次产生 `8589934593`、`4294967298`、`8589934593`，原文件和原范围发生碰撞。新版四组第三笔均为 `12884901889` | `tickets/*-{before,current}/id` |
| 保存和领取 | 两个架构 × 两种宽度，每组 62 次普通内核启动、340 条命令。合计 248 次启动，1,360 条命令。重启后从新打开的文件取回完整身份、状态和结果 | `tickets/*-current/{reserve,write,claim}*` |
| 并发和隔离 | 两个请求同时提交各写一次。两进程抢同一笔只提交一次。两个槽同属一个文件时按标签分别找回。槽满时第三笔受保护写被拒 | `write*.log`、`same*.log`、`claim*.log` |
| 日志切点 | 每组先预留、取消、再次预留、提交，分别停在重做块就绪、日志头发布和安装完成，共 12 份。另取服务替换前后 5 份。合计 68 份切点镜像 | `cuts/run.log`、`cuts/io.json`、`cut-*.json` |
| 原自动配对路径 | 每组正常双客户端产生两张待确认收据。分别用合写前的实际快照，以及仅收据扇区完成、仅日志头扇区完成两个构造，各先确认 0 或 1，共 24 组 | `pair/confirm.img`、`pair/receipt-only.img`、`pair/clear-only.img` |
| 升级旧记录 | 在预置新用户程序的盘上用旧内核真实生成两个无标签的待确认结果，再用普通新内核启动，两种顺序共 8 组 | `upgrade/pair`、`old-confirm*.log` |
| 复用与拒绝 | 同槽、同 inode、同偏移、同长度下，直接提交过期 ID 被拒，盘面不变。删除并重用 inode 后不继承旧记录。每组另拒绝 5 种异常表 | `*-late.log`、`retire.log`、`bad-*.log` |
| 调用者退出 | 四组各在写入受理前、受理后进入事务前、写入已提交但回复未交付、确认已完成但回复未交付四个位置结束调用者。重启分别找回预留、已提交、已提交、已确认 | `edges/*/{before,active,commit,ack}.serial` 及 `recover-*.json` |
| 发号上限 | 构造仅剩两个可分配键的盘。通过普通接口发完两键，取消一笔，另一笔跨启动提交和确认。仍有可用槽时拒绝再分配 | `edges/*/{limit,limit-write,limit-ack,no-wrap}.log` |
| 完整用户程序 | 双槽基础配置及两种合写宽度，各在两端跑同盘三次重启。核对首次确认、重复确认、迟到确认和取消 | `cli/*/boot-*.log` |
| 原有覆盖 | 272 个配对或共享描述符用例，28 个独立槽用例，24 个旧测试接口恢复组合，16 个客户端退出用例 | `cases`、`slots`、`cancel` |
| 双架构回归 | 默认、整块与三扇区各 30/30 套，均含两端各 69 个上游用例。三个配置各跑两架构总集成 | `matrix`、`wide`、`narrow`、`riscv`、`loongarch`、`integration` |
| 文件模型 | 三扇区版两端、三个种子、1/3/8 核共 18 组，三卷 55,296 步，162 次服务替换 | `model` |

上述包含关系不能直接相加。62 次是每组公开接口用例的启动数，覆盖恢复盘与构造反例，不含采集插桩、旧 ID 对照、完整镜像演练、旧测试接口和离线复读。控制台出现两次同样的汇总是实跑后再做一次离线复核。

### 为什么结果可复核

1. **持久化边界**　预留和取消只更新收据表。提交把文件块和成功收据放进同一事务。日志头发布前重启能找回前态，发布后重启得到新态。完整身份不依赖服务 PID，查询或重复确认不写盘。
2. **回复丢失**　每组在正式写入前、提交后、确认后分别让文件服务退出。新进程用原 ID 查询，分别观察到 −2 和 4。前者经应用再次查明仍为预留后才提交。后者仅领取结果。确认回包丢失后，服务可重试 ACK，设备增量为 0。
3. **独立确认**　对停机根卷作逐字节比较。首次独立 ACK 只改变第 `1024+68+32×slot` 字节的状态。整块和三扇区配置分别同步写 1,024 或 512 B。重复和迟到确认不产生写入。查回的编号来自应用输出，重新提交的输入不能靠猜测编号通过。
4. **内核边界**　停在事务内部与精确丢回包使用临时插桩副本。真正处理恢复请求的程序运行在插桩前的普通 `kernel/kernel` 上，检查符号、编译选项、串口命令、设备计数、日志清零、文件分配及重启前后根卷。不会用旧的私有日志测试调用替代生产入口。
5. **证据限制**　QEMU 使用三个虚拟核和 `cache=directsync`，模拟器重新启动及按完整扇区拼接快照均有记录。不等价于真机断电试验。标签用于关联请求，不提供用户间授权。没有对 ext2、FAT32 宣称同等双槽语义。

### 进程退出和编号耗尽

[补测](../../integration/ticket_exit.py)使用 `checks` 中已验过的预留盘和已提交盘。临时内核仅负责在指定边界让调用者退出。串口须出现同一个 PID 和操作号的脱离记录，已受理的请求须等日志完成安装才能返回 shell。普通内核重启后校验整个根卷。四处退出对应设备写入次数为 0、5、5、1。预留状态可以补交一次，其余只领取或确认。已确认位置再确认不写盘。

上限用例仅把发号键和反码设为 `0xfffffffd` 与 `2`。真实发放的最后两个 ID 为 `18446744065119617025` 与 `18446744069414584321`，最大标签为 `4294967295`。最后一次启动仍能看到已确认的结果 3，给另一个文件预留返回失败，整卷没有变化。没有实际循环分配四十多亿次。

补测另计 4 组，每组 8 次正常启动、18 条命令，合计 **32 次普通内核启动和 72 条命令**，另有 16 次插桩停机。只统计最终归档的实跑。故障和上限补测共 172 个原始文件，见 `edges.tar.xz`。

## 第一场双架构性能对照

同机 Linux ext4，QEMU 8.2.2、三个虚拟核及 `cache=directsync`，宿主 CPU 为 `4,6,8,10,12,14`。每批单人 256 次或两人各 128 次，均为 4 B 覆写。遍历四个对照项的 24 种顺序，每批都核对日志、设备写入、收据、全卷差异并冷启动复读。首场共 1,536 批。以下为每组 24 批吞吐中位数，变化先对每轮两者求比再取中位数。

**普通写升级**　前后两个版本相同宽度的内核对照。每个架构 576 批，吞吐、延迟和排队使用独立构建。下面是正常内核的吞吐。两次计时的设备耗时有波动，暂不将小幅升降解释为稳定的提速或回退。

| 架构 | 客户端 | 配置 | 首轮旧 → 新，次/秒 | 首轮同轮变化（胜） |
| --- | --- | --- | --- | --- |
| LoongArch | 1 | 整块 | 154.76 → 152.07 | +2.04% (15/24) |
| LoongArch | 1 | 三扇区 | 154.48 → 152.48 | -0.41% (11/24) |
| LoongArch | 2 | 整块 | 299.94 → 311.59 | -0.30% (12/24) |
| LoongArch | 2 | 三扇区 | 290.62 → 296.03 | +2.47% (15/24) |
| RISC-V | 1 | 整块 | 229.00 → 230.34 | -0.50% (11/24) |
| RISC-V | 1 | 三扇区 | 235.29 → 238.39 | -0.56% (12/24) |
| RISC-V | 2 | 整块 | 406.57 → 413.79 | +3.93% (17/24) |
| RISC-V | 2 | 三扇区 | 417.93 → 425.63 | +5.20% (15/24) |

**显式跟踪**　新版同内核同程序同盘，对照普通写与显式预留、提交、领取、确认。每架构 192 批。显式请求先保存身份，两个客户端目前分别提交，首次独立确认前每笔有 4 次预留写入和 5 次提交写入。

| 架构 | 客户端 | 配置 | 普通 → 显式，次/秒 | 同轮吞吐变化 | 每批写次数 | 每批 KiB |
| --- | --- | --- | --- | --- | --- | --- |
| LoongArch | 1 | 整块 | 82.55 → 48.98 | -40.27% | 1536 → 2560 | 1792 → 2816 |
| LoongArch | 1 | 三扇区 | 80.72 → 49.35 | -38.92% | 1536 → 2560 | 1664 → 2688 |
| LoongArch | 2 | 整块 | 165.97 → 48.88 | -69.96% | 768 → 2560 | 1152 → 2816 |
| LoongArch | 2 | 三扇区 | 169.40 → 50.60 | -69.94% | 768 → 2560 | 1088 → 2688 |
| RISC-V | 1 | 整块 | 238.57 → 133.22 | -41.97% | 1536 → 2560 | 1792 → 2816 |
| RISC-V | 1 | 三扇区 | 239.73 → 146.24 | -40.24% | 1536 → 2560 | 1664 → 2688 |
| RISC-V | 2 | 整块 | 471.74 → 147.46 | -68.07% | 774 → 2560 | 1157 → 2816 |
| RISC-V | 2 | 三扇区 | 432.97 → 139.79 | -66.70% | 774 → 2560 | 1092.5 → 2688 |

[普通写](results.csv) · [同轮变化](comparisons.csv) · [显式协议](cost.csv)。原始记录在 `performance.tar.xz`。下一场交换架构执行次序，复测全部批次，补报每批 P99 与全部调用 P99。

## 从归档离线复查

在 [开发容器](../../../README.md) 仓库根目录执行，使用 Python 3.12、GNU tar、sha256sum 和现有文件系统检查工具。请在支持稀疏文件的临时目录预留约 4 GiB。逻辑镜像长度合计约 31 GiB，新建的稀疏文件实际占用约 2.7 GiB。不要把几千个镜像直接解到 Windows 桌面。根卷专项只保留前 2,000 KiB，不能当作三卷交付盘使用。

```bash
set -eu -o pipefail
export PYTHONDONTWRITEBYTECODE=1
d=tests/evidence/proj7-ticket-recovery-1227
(cd "$d" && sha256sum -c SHA256SUMS)
work=$(mktemp -d)
echo "$work"
base="$work/checks"
mkdir "$base"
python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
  "$d/checks.tar.xz" | tar -xf - -C "$base"
cmp "$d/version" "$base/version"
bash tests/release/replay.sh "$base"
python3 tests/integration/replay_ack.py "$base"
python3 tests/integration/test_ack_replay.py "$base"
python3 tests/integration/replay_tickets.py "$base"
python3 tests/fs_model/audit.py --full "$base/model/riscv" "$base/model/loongarch"
python3 tests/fs_model/test_audit.py "$base/model/riscv/14029-8"
edges="$work/edges"
mkdir "$edges"
python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
  "$d/edges.tar.xz" | tar -xf - -C "$edges"
(cd "$edges" && sha256sum --quiet -c SHA256SUMS)
python3 tests/integration/ticket_exit.py "$base" "$edges" --replay
```

`replay.sh` 先按内部清单检查每个文件。其后几项对原始设备计数、日志、回复、冷启动盘和外部文件模型逐项复算。`rejected` 表示验证器正确识别了故意改变的副本。`tickets/*-current/roots` 中的镜像按内容摘要去重，`*.json` 给出每条命令前后的观测。

## 重新采集故障用例

需有本仓库完整 Git 历史，包含旧版和生产版。每次用一个新目录。建议逐组在一次性容器的临时目录里跑，将必要结果打包后再退出。

```bash
set -eu -o pipefail
cd "$(git rev-parse --show-toplevel)"
pin=$(head -1 tests/evidence/proj7-ticket-recovery-1227/version)
prior=e5afa351acf58fb78ecb63f2f673886a4b832403
dest=$(mktemp -d)
echo "$dest"
git rev-parse "$pin" "$pin:src" > "$dest/version"
for arch in riscv loongarch; do
  for mode in wide narrow; do
    opt=()
    if [ "$mode" = narrow ]; then opt=(--sector-ack); fi
    for rev in "$prior" "$pin"; do
      tag=current
      if [ "$rev" = "$prior" ]; then tag=before; fi
      out="$dest/tickets/$arch-$mode-$tag"
      python3 tests/integration/run_tickets.py "$arch" "$rev" "$out" "${opt[@]}"
      python3 tests/integration/run_tickets.py "$arch" "$rev" "$out" "${opt[@]}" --replay
    done
  done
done
python3 tests/integration/ticket_exit.py "$dest" "$dest/edges"
python3 tests/integration/ticket_exit.py "$dest" "$dest/edges" --replay
```

[原配对与总集成的复跑说明](../proj7-ack-queue-1227/README.md)中沿用六种配对参数和三套构建，改用本页 `version` 首行的生产号。各目录分别生成，不能从别的提交复制通过记录。总集成默认配置加 `--ack --two-writers`，两种合写配置各加 `--ack`。模型使用三扇区配置。

### 离线重算性能表

沿用上一步的 `d`、`work`、`base`。`bench` 保存旧版与新版普通写的原始结果，`cost` 保存同一程序显式预留与普通写的结果。复核时还会逐个比较用于计时和用于故障恢复的内核装载摘要。

```bash
perf="$work/performance"
mkdir "$perf"
python3 -c 'import lzma,shutil,sys;shutil.copyfileobj(lzma.open(sys.argv[1]),sys.stdout.buffer)' \
  "$d/performance.tar.xz" | tar -xf - -C "$perf"
cmp "$d/version" "$perf/version"
(cd "$perf" && sha256sum --quiet -c SHA256SUMS)
python3 tests/baseline_compare/verify_ack_queue.py "$perf" "$work/derived" --tickets
python3 tests/baseline_compare/ticket_cost.py replay "$perf" "$base" "$work/derived/cost.csv"
for item in results comparisons cost; do
  cmp "$d/$item.csv" "$work/derived/$item.csv"
done
```
