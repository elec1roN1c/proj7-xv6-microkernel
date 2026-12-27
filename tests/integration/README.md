# A 总集成与现场演示

[正式应用恢复](../../docs/proj7-request-recovery.md)可在普通双槽内核上复现。用 `run_tickets.py` 收集旧版对照和普通内核结果，`replay_tickets.py` 离线复核[四组证据](../evidence/proj7-ticket-recovery-1227/README.md)。`ticket_exit.py` 复用同批磁盘，补测调用者退出、最后两个请求键，以及另一槽待确认时复用中断的恢复结果。下文的 `run_slots.py` 仍用于检查旧式测试入口。

本分支的[联合确认与日志合写专项](../evidence/proj7-ack-queue-1227/README.md)包含两种确认宽度的运行命令与验收结果。`run_pair.py` 检查服务替换与日志边界，`run_slots.py` 检查重启后分别确认和复用，`run_cancel.py` 检查客户端退出与共享引用续写。离线复查执行 `replay_ack.py`。以下为原总集成入口。

在项目开发容器的仓库根目录运行。需要完整的开发工具链和目标提交的 Git 对象。仅检出主线最近一个提交也能跑 HEAD。启用双写者与 ACK 时每个架构建议预留 10 GiB 结果空间，另留编译临时空间。测试从指定提交导出 src，使用当前检出的测试脚本。未提交的生产改动不会进入镜像。

```sh
set -eu
bash tests/check_env.sh
python3 tests/integration/test_fs_write_trace.py
python3 tests/backend_route/test_create_exits.py
python3 tests/service/test_check_ext2_read_route.py
out=$(mktemp -d)
echo "$out"
sha=$(git rev-parse HEAD)
for arch in riscv loongarch; do
  python3 tests/integration/run.py "$arch" "$sha" "$out/$arch" >"$out/$arch.txt" 2>&1 || {
    tail -40 "$out/$arch.txt"
    exit 1
  }
  cat "$out/$arch.txt"
done
```

## 三卷服务读取与挂载盘写入

`lookup` 用三块目录验证只读打开、精确匹配优先、换代和畸形回复。op 8 匹配 xv6，op 6 匹配 ext2，op 7 匹配 FAT32 短名和长名。按三个停机卷核对指定请求的回复。自 `71a77f7` 起，查询消息最后 16 字节为小端设备号和 14 字节名字，追踪中的 args[2] 还包含名字前六字节。接收端回复前恢复设备字段。专项内核同时禁止通过 ipc_data 另取目录名和调用原内核扫描入口，旧版本请用对应版本的测试脚本。三后端路由表中的只读重开须按路径分别出现 `8`、`8+6` 和 `8+7`，创建或首写被打断时也要验证新进程的接收顺序。

本分支的 `run.py` 使用最新协议，需要检出同版本的测试脚本。ext2 的 274429、274432、274437 均走 op 4，后两片由服务依次读取二级表、一级表和数据。测试内核拒绝原物理块映射。FAT32 的 op 5 使用首簇和绝对偏移，按停机分区核对跨簇数据、ELF 和换代后的请求。旧记录须用当时的脚本重放。

`files` 核对两卷覆写时服务提出的位置、停机镜像和块写完成。`ext2` 和 `fat32` 分别检查覆写前后服务退出、错误目标、共享偏移和重启。ext2 另查首写的空闲块、位图、零填充及四类拒绝。详见[证据说明](../evidence/proj7-a-fs-1217/README.md)。

## 双写者与合并提交实验

在上面的 `run.py` 命令末尾加 `--ack --two-writers` 可同时跑单块 ACK 窗口和排队写者。单独复跑本次两个实验用下面的命令。保留所有镜像时每架构另需约 7.5 GiB 空间。两个脚本均在临时目录导出指定提交，不改工作区内核。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
for a in riscv loongarch; do
  python3 tests/integration/run_two_writers.py "$a" 33b0dbb "$out/writers/$a"
  python3 tests/integration/run_batch_probe.py "$a" 33b0dbb "$out/group/$a"
done
```

- `writers` 使用正常文件系统服务、两个子进程、一个启动管道。每端须有 14 个 PASS。`separate` 写不同文件，`shared` 经 dup 和 fork 共享偏移。目录编号 0 是无插桩对照，1、2 是按实际排队顺序选择退出时的写者。每个故障目录保留在线日志、切断镜像、最终镜像和两次普通内核重启记录。`pair done` 在交还写门之前记录，父进程另查子进程返回值和剩余字节。
- `group` 单独使用 `kernel-journal-test`。每端 14 个 PASS 包含两个故意覆盖收据的反例。只比较预分配文件上指定操作的设备写入量。这里没有运行两个客户端或线上合并协议。实验镜像的第二张收据位于根盘第 1 块偏移 96，不能直接用作主线开发盘。

[场景编号、预期结果和归档](../evidence/proj7-a-two-writers-1214/README.md)

## 双收据槽验收

在开发容器的仓库根目录执行。`fd5f5a2` 为本次内核版本，使用包含本目录测试脚本的检出。每次用新输出目录。`run_slots.py` 自动在临时源码目录编译双槽内核，普通内核不含测试调用。`run_batch_probe.py` 对较早的 `33b0dbb` 仍使用当时的临时补丁，对新版本直接编译双槽实现。

```sh
set -eu
out=$(mktemp -d)
echo "$out"
rev=fd5f5a2
for a in riscv loongarch; do
  python3 tests/integration/run_slots.py "$a" "$rev" "$out/slots/$a"
  python3 tests/integration/run_batch_probe.py "$a" "$rev" "$out/batch/$a"
  python3 tests/integration/run.py "$a" "$rev" "$out/default/$a" --ack --two-writers
  CPPFLAGS=-DPROJ7_DUAL_RECEIPTS python3 tests/integration/run.py "$a" "$rev" "$out/dual/$a" --ack --two-writers
done
```

每架构专项应有 `f0 f1 s0 s1 legacy live0 live1` 七项 PASS。`f` 为不同文件，`s` 为同一文件，末位是先确认的槽。`live` 通过测试服务对指定 ACK 返回未知来保留两条活跃请求。`legacy` 用单槽布局检验兼容性。`.bin` 是每个停点的 1 KiB 超级块，`io.json` 来自制造日志切断的阶段，阶段间设备写增量见脚本标准输出。所有测试盘均来自副本，双槽盘不能交给只识别第一张收据的旧内核继续写。

宿主状态机和串口解析检查可先单独运行。

```sh
set -eu
for mode in default dual;do
  flags=
  if test "$mode" = dual;then flags=-DPROJ7_DUAL_RECEIPTS;fi
  cc -O2 -std=gnu11 -fno-builtin -ffunction-sections -fdata-sections -Wl,--gc-sections $flags tests/service/root_write_test.c -o /tmp/receipts
  /tmp/receipts
done
python3 tests/integration/test_fs_write_trace.py
```

完整用户测试应在内核源码等同于 `fd5f5a2` 的干净测试目录中运行。该脚本会重建镜像，分开目录可保留各自的日志。

```sh
for a in riscv loongarch; do
  bash tests/full_usertests.sh "$a"
  CPPFLAGS=-DPROJ7_DUAL_RECEIPTS bash tests/full_usertests.sh "$a"
done
```

[逐步预期、测试边界与证据](../evidence/proj7-a-dual-receipts-1215/README.md)

## 真实双客户端合并提交

在开发容器的仓库根目录运行。本段使用 `e138fac` 的内核。当前脚本复跑旧内核要加 `--legacy-redo`。性能对照另需本地有 `41290d3` 和 `cfa1f88` 两个 Git 对象。两个构建开关一起打开才启用合并，普通构建维持单槽。切换标志时要重新编译，并隔离磁盘镜像。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
rev=e138fac
flags="-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES"
for a in riscv loongarch; do
  python3 tests/integration/run_pair.py "$a" "$rev" "$out/pair-$a" --legacy-redo
  CPPFLAGS="$flags" python3 tests/integration/run.py "$a" "$rev" "$out/integration-$a" --ack
  python3 tests/integration/run.py "$a" "$rev" "$out/default-$a" --ack --two-writers
done
# Choose six available logical CPUs on this host and keep them fixed.
for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run_pair.py "$a" "$rev" "$out/perf-$a"
done
```

原验收的 16 项专项涵盖合并成功、4 个服务退出位置、2 个日志断电位置、2 个切断盘复用场景和 7 个共享偏移场景。当前脚本额外检查回写后清头前断电，旧内核共 17 项。故障内核只在临时源码中等待相邻写者并设置停点。冷启动、切断盘复用和吞吐对照不带这些停点。旧 `--two-writers` 脚本要求两个独立 WRITE，留给串行版本。

性能脚本每端跑 36 批吞吐和 36 批延迟。`samples.csv` 的 `speed` 行看 `ops`，`latency` 行看 `p95/p99`。每行记录设备计数和重启前后核对过的两槽。每批 256 次 4 字节覆写，按各架构自己的时钟刻度比较尾延迟。LoongArch 出现 hart 启动横幅后、init 输出之前超时，仅在磁盘哈希不变时最多再启动两次。保留 `boot-timeout` 日志，应用命令发出后不重试。[数据和判读](../evidence/proj7-a-client-pair-1215/README.md)

## 合并三块重做日志

在仓库根目录的开发容器内运行。使用 `670a75b` 内核，另需本地有 `41290d3`、`cfa1f88`、`96b45bb` 三个历史提交。保持各次测试盘独立，换编译开关前清理旧构建。下面的脚本在临时目录编译。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
rev=670a75b
flags="-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES"
for a in riscv loongarch; do
  python3 tests/integration/run_pair.py "$a" 96b45bb "$out/old-$a" --legacy-redo
  python3 tests/integration/run_pair.py "$a" "$rev" "$out/new-$a"
  CPPFLAGS="$flags" python3 tests/integration/run.py "$a" "$rev" "$out/pair-$a" --ack
  python3 tests/integration/run.py "$a" "$rev" "$out/default-$a" --ack --two-writers
done

# Use the same six available logical CPUs for both runs.
for a in loongarch riscv; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run_pair.py "$a" "$rev" "$out/perf-$a" --redo
  python3 tests/baseline_compare/analyze_redo.py "$out/perf-$a"
done
for a in loongarch riscv; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/recheck_tail.py "$a" "$rev" "$out/tail-$a"
done
```

每端旧版 17 项、新版 19 项。`ok/io.json` 中 `before → staged` 应从 3 次降到 1 次，仍为 3072 字节。之后五段依次写 1、3、1、1、1 次。`installed` 在回写完毕但日志头未清时断电。`kick` 和 `reply` 在块服务发出设备通知后、完成尚未回复时退出。替代服务必须用新的 PID 和 IPC 令牌重试同一段数据。

`--redo` 在同一架构上复用北航应用和初始盘，四版平衡轮换 8 轮，每版单、双客户端各测吞吐和延迟，每批 256 次 4 B 覆写。共 128 批及 128 次重启校验。单客户端始终应为 1536 次设备写。双客户端每成功合并一组，新版相对两笔单写少 4 次请求，上版少 2 次。完成其他回归后再计时。`recheck_tail.py` 另测新旧两版各 12 批单客户端延迟，交替先后顺序，不并入四版主对照。[双架构实测和原始记录](../evidence/proj7-a-redo-1215/README.md)

## 单客户端分段计时与扇区确认

在开发容器的仓库根目录执行。需要本地保留 `41290d3`、`cfa1f88`、`96b45bb`、`6c0be5e` 和 `1837589`。性能测试串行运行，若主机 CPU 编号不同，请把整个实验统一绑到同一组六个可用逻辑 CPU。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
echo "$out"
rev=1837589
flags="-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_SECTOR_ACK"
for a in riscv loongarch; do
  python3 tests/integration/run_pair.py "$a" 6c0be5e "$out/refpair-$a"
  python3 tests/integration/run_pair.py "$a" "$rev" "$out/pair-$a" --sector-ack
  python3 tests/integration/run_slots.py "$a" "$rev" "$out/slots-$a" --sector-ack
  CPPFLAGS="$flags" python3 tests/integration/run.py "$a" "$rev" "$out/int-$a" --ack
  python3 tests/integration/run.py "$a" "$rev" "$out/default-$a" --ack --two-writers
done
for a in riscv loongarch; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/single_cost.py "$a" 6c0be5e "$out/single-$a"
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/single_cost.py "$a" 6c0be5e "$out/cost-$a" --phases
done
for a in loongarch riscv; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/run_pair.py "$a" "$rev" "$out/ack-$a" --sector-ack
  python3 tests/baseline_compare/analyze_redo.py "$out/ack-$a" --sector-ack
done
for a in loongarch riscv; do
  taskset -c 4,6,8,10,12,14 python3 tests/baseline_compare/recheck_tail.py "$a" "$rev" "$out/tail-$a" --sector-ack
done
```

`single_cost.py` 比较 `96b45bb` 和 `6c0be5e` 的单客户端路径。诊断构建在每批结束后输出一次分段计数，仅适用于这里的单写者。后两项比较 `6c0be5e` 和启用扇区确认的 `1837589`。注意不要把两组 CSV 中的 `previous` 混用。

每端旧版合并提交 19 项、扇区确认版 23 项、独立槽位 7 项。`ack1-kick` 和 `ack1-reply` 分别让块服务在第一笔 ACK 通知设备后、完成未回复时退出，`ack2-kick` 和 `ack2-reply` 对第二笔执行同样的操作。核对两笔 ACK 各自的请求序列、重试 PID、IPC 令牌和重启后的盘面。检查 `pair-*/ok/io.json`，两次 ACK 各产生 1 次 512 B 写入。槽位测试中重复、过期确认不写盘，确认仅改变偏移 68 或 100 的一个字节。性能批次均有重启检查。[分段占比、性能表和故障记录](../evidence/proj7-a-sector-ack-1215/README.md)

## 如何判读

| 输出目录 | 检查 | 证据 |
| --- | --- | --- |
| root | 普通写、读等待、提交前退出、提交后缺回复、确认后缺回复 | before、observed、ack 下的 run.log、check.log、at-window.img 和 disk.img。宿主判定器独立核对文件和收据 |
| files | xv6、ext2、FAT32 的普通内核与观察内核结果相同。核对创建、首写、覆写、冷读和 EOF | routes.csv 共 42 行。结合串口核对服务操作码和目标卷块完成。每卷另测 4 次退出，见 exit-*-create-exit.txt |
| exec | /init 和三后端冷启动、段读取时换代 | routes.csv 共 7 行。RETRY 要有不同 PID，缓存命中允许没有新设备读 |
| ext2、fat32 | 已有范围覆写，各跑普通内核、观察内核无故障、写前退出、写后未回复退出 | 每卷在 ordinary-0 和 observed-0/1/2 下核对返回值、共享偏移与同盘重启 |
| block | 日志数据、日志头及收据回写期间块服务退出 | control 为无故障对照。对比 cut-reboot 与 final-reboot 两类启动 |

总入口使用 [三后端验收](../backend_route/README.md) 的 `--create-exits`。三卷的创建、首写、覆写共 9 个阶段均须有匹配的文件服务接收记录。缺少任一项时脚本非零退出。关闭、重开等阶段的 `fs_received` 可以为空。创建和首写各在执行前和完成后未回复时退出，检查请求标识、旧进程到新进程的交接，以及最后一代收到的读请求。单独重启读回 `seedDATA` 后再核对覆写用例的 `NEXTDATA`，两组使用独立镜像。

逐行比较 ELF 表前请对齐交叉工具链。对 `317eafe` 的 RISC-V 实测中，GCC 11.1 和 13.2 生成的 `/go` 装载总量相差 48 字节，后者多读了一个 FAT32 簇的前 9 字节。[两次结果与复跑命令](../evidence/proj7-b-merged-fs/README.md)

## 现场取证

下列命令沿用上面的 out。先保留原始串口，再投影关键行。旧 PID、请求号由本轮实际输出决定。

```sh
for arch in riscv loongarch; do
  echo "$arch"
  grep -E '^fswcheck: (begin|end)|^fswtrace: (cut|recv .*op=17922 |reply .*op=17923 )' "$out/$arch/root/observed/run.log"
  grep -E '^(before:|commit:|ack:|at-window.img:|disk.img:)|CREATE and FIRST_WRITE exits PASS' "$out/$arch.txt"
  grep -E '^mutation (cut|replacement)' "$out/$arch/files/exit-fat32-create-exit.txt"
  cat "$out/$arch/exec/routes.csv"
done
```

## 补齐主线回归

下列命令测试当前检出。测试候选前请先检出该版本，避免混用不同 src。完整回归、服务与 IPC、块设备在途、控制台输出和文件读取中断分别保留日志。

```sh
make verify-all
for arch in riscv loongarch; do
  bash tests/verify_a.sh "$arch" 20 "$out/verify"
  bash tests/service/run.sh "$arch" gate
done
python3 tests/console_svc/run_inflight.py "$out/console"
python3 tests/service/run_fs_inflight.py "$out/read"
python3 tests/block_svc/run_inflight.py "$out/block"
```

## 来源与负对照

原单写者验收的六个测试文件来自 A 验收提交 `c599ed26795bb07ac8297f21138b9a395404ff66` 的 tests/service，已应用仓库内 [B 的三窗口补丁](../evidence/proj7-b-formal-write/a-extra-windows.patch)。故障只在测试内核触发。

保留历史提交时，可在当前检出中用以下两条命令分别验证负对照，预期均非零退出。

- `python3 tests/integration/run.py riscv adafbea "$out/pre-create"` 会生成完整文件表，在第一处缺失时报 `xv6 create missing SVC_FS delivery`。该版已支持 FAT32 覆写，三卷创建和首写尚未接入。
- `python3 tests/exec_route/run.py riscv b4ccb16 "$out/pre-exec"` 单独核对 ELF 路径，在 /init 报 `missing or wrong FS delivery`。单独运行可避开更早的文件检查。

[12 月 14 日合并验收](../evidence/proj7-a-integration-1214/README.md) · [12 月 13 日双架构结果](../evidence/proj7-a-integration-1213/README.md) · [答辩演示](../../docs/proj7-defense/README.md)
