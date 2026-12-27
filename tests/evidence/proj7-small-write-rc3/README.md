# 单槽短覆写与原版日志的同机对照

2026 年 12 月 27 日，在同一台 i7-14650HX 上以三种默认构建交叉实测。每轮每种配置各做 256 次 4 B 覆写。下表中间三列为每秒写入笔数的中位数，最后两列按同一轮的吞吐比计算变化率后再取中位数，并给出 RC3 更快的轮数。

| 架构 · 客户端数 | 北航 | RC2 | RC3 | RC3 相对 RC2 | RC3 相对北航 |
|---|---:|---:|---:|---:|---:|
| LoongArch · 1 | 258.17 | 239.56 | 454.98 | +84.62% · 6/6 | +78.33% · 6/6 |
| LoongArch · 2 | 492.42 | 248.54 | 492.18 | +100.18% · 6/6 | -0.09% · 3/6 |
| RISC-V · 1 | 249.68 | 343.08 | 643.52 | +87.91% · 6/6 | +160.17% · 6/6 |
| RISC-V · 2 | 256.47 | 338.04 | 628.28 | +83.47% · 6/6 | +154.42% · 6/6 |

**设备端的变化。** 在这两种架构、两种并发数下，RC2 每批向设备提交 1,536 次写、1,792 KiB，RC3 每批 768 次写、768 KiB。RC3 仍逐笔确认，单次写依次发布收据与重做数据、安装文件内容、确认并释放重做记录。详情见 [短写路径](../../../src/kernel/fsredo.c) 和 [测量摘要](summary.txt)。本次比较包含文件服务及块服务的同期变更，无法把全部吞吐变化单独归因于日志方案。

**测试边界。** [pairbench](../../baseline_compare/pairbench.c) 在每种架构只用北航用户库编译一次。由北航内核准备两个 64 KiB 文件，每批恢复相同的初始整盘。单客户端在第一个文件上连续写 256 次。双客户端分别写各自的文件，各 128 次。写入都在根卷已有的第一个块内。未测追加、跨块、共享描述符、其他卷或长时间负载。北航没有提供本项目的请求收据。六轮差值很小时不据此宣称稳定领先。

## 版本、计时和校验

- `buaa` 为北航 `41290d3`，`team` 为 RC2 `ad09b3b`，`candidate` 为 RC3 `bf3c630`。RC3 的生产树为 `75c7416e722c1193f6523293a06d3a8896fcc0b5`。绕开可选配对开关，未插入内核计时探针。完整提交、生产树、镜像与可执行文件摘要见归档中的 `manifest.json` 和 `build.json`。
- 在断网容器中串行运行 QEMU 8.2.2，虚拟核数 3，`cache=directsync`，固定宿主逻辑核 4、6、8、10、12、14，来宾磁盘位于容器普通可写层。每种架构完整轮换三个内核的六种次序，交替安排单、双客户端的先后。应用打开文件并发出 READY 后，从宿主放行到全部写者退出且收到 ! 为止计时。QMP 在该区间两侧取计数差值。冷启动和核对不计时。
- 两架构共 72 批计时，72 次同盘冷启动校验。每批的来宾核对所有 write 返回值和子进程状态。冷启动再逐字检查两份文件。宿主核对停止时和重启后的根分区完全一致，独立检查数据、块映射、空闲位图、日志头、收据和重做区，归档保留初始根分区和每批变更块。另有 5 次进入 shell 前的超时，保留在 `loongarch/2-2-buaa.reboot.boot-timeout-1.log`、`loongarch/3-1-buaa.reboot.boot-timeout-1.log`、`loongarch/4-1-buaa.reboot.boot-timeout-1.log`、`loongarch/4-1-buaa.reboot.boot-timeout-2.log`、`loongarch/5-2-buaa.reboot.boot-timeout-1.log`。校验磁盘未变后仅重试启动，不重测已计时区间。

## 复核方法

在交付容器的工程根目录执行。下列命令只复核[原始归档](raw.tar.xz)，不启动虚拟机。SHA-256 为 `d6384f71807d500f045210a2c14da2fb8e6c057d251ab5845f2b8bededa97ca3`。

```sh
set -eo pipefail
d=$(mktemp -d)
e=tests/evidence/proj7-small-write-rc3
python3 -m tarfile --filter data -e "$e/raw.tar.xz" "$d"
python3 -B tests/baseline_compare/rc3_replay.py "$d" | cmp - "$e/summary.txt"
```

[复核程序](../../baseline_compare/rc3_replay.py)从每份归档还原变更后的根卷，比对各轮记录、串口终态和冷启动摘要，复算吞吐及设备计数。重新计时另需包含上述三份提交的开发仓库和当前[测量脚本](../../baseline_compare/rc3_compare.py)。主机逻辑核不同可替换下方核心列表。各版本须保持相同的核心集合，避免同时运行其他模拟器。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
for arch in loongarch riscv; do
  taskset -c 4,6,8,10,12,14 python3 -B tests/baseline_compare/rc3_compare.py "$arch" bf3c630386d5754ff4d54b1093798c3e2f4ef52a "$out/$arch"
done
python3 -B tests/baseline_compare/rc3_replay.py "$out"
```
