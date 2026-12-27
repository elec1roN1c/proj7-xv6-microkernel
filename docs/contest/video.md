# Dedsec · RC3 演示视频 / Video guide

[百度网盘 · Watch on Baidu Netdisk](https://pan.baidu.com/s/1ah9EwgZ-B0Rz0Q0VNCsouA?pwd=bdpa)　·　提取码 / Access code `bdpa`　·　`Dedsec-RC3.mp4`　·　1080p

[中文说明](../../README.md) · [English README](../../README.en.md) · [English chapters](#english)

## 中文

两份磁盘停机时都读到 `seedDATA`。为什么一份重启后仍是旧值，另一份却读到 `NEXTDATA`？在播放器中拖动到下表时间，或从 12:48 直接查看两份磁盘的结果。全片约 13 分 27 秒，由 A 用中文讲解并录制旁白，内嵌中文字幕。

| 起点 | 章节 | 可核对的内容 |
|---|---|---|
| 00:00 | 两份磁盘 | 从偏移 0 覆写 4 B。停机时，两份文件的长度和原位置内容相同。 |
| 01:00 | 服务接替 | 四个用户进程通过 IPC 协作。01:38 起观察块服务换代，以及 xv6、ext2、FAT32 的原盘冷读。 |
| 02:30 | 创建前的预查 | 服务查名后退出，内核为何必须重新查询？核对操作码 15 和两端各 21 条错误回复。[查名设计](rc3-namespace.md) |
| 03:56 | 从选块到追加 | 区分应用返回、服务收件和设备 I/O。观察选块冲突，再看普通日志如何处理追加。 |
| 05:22 | 确认写入结果 | 比较提交前退出、丢失写入回复和丢失确认回复时的返回值、收据与共享偏移。[实跑步骤](../../tests/integration/README.md) |
| 06:40 | 同扇区发布 | 根卷单块内短覆写的 368 B 上限。看收据与重做记录如何把常见路径从 6 次设备写降至 3 次。[实验条件](../../tests/inline_redo/README.md) |
| 07:59 | 清除旧记录 | 再次停机后，旧记录不能覆盖后写入的 `LATE`。08:41 起区分回归套件和文件模型。[双架构验收](../../tests/evidence/proj7-rc3/README.md) |
| 09:23 | 回收与写入 | FAT32 在第 951 步中断，两端各回收 39 个簇。10:01 起看双客户端写入的设备请求数与吞吐。 |
| 10:49 | 六轮对照 | 按轮比较北航、RC2、RC3。LoongArch 双客户端相对北航的中位差为 −0.09%，没有稳定领先的证据。[原始计时](../../tests/evidence/proj7-small-write-rc3/README.md) |
| 12:09 | 复盘与结论 | 12:19 检查旧验收脚本漏掉的预查，12:48 揭晓重启结果，13:15 显示[容器内复验命令](../../README.md#快速开始)。 |

片中终端由脚本操作。三卷复制、文件服务退出和 FAT32 回收取自 QEMU 实跑，部分等待已剪短。短覆写恢复和性能对照使用留存的分区及计时样本。片中导出号 `7948254` 对应录屏用副本，与本包的验收提交 `bf3c630`、生产源码树 `75c7416e` 一致。可对照 [VERSION](../../VERSION) 的后两行。

## English

Both disks contain `seedDATA` at shutdown. Why does only one return `NEXTDATA` after reboot? Seek to the times below in the player, or jump to 12:48 for the answer. Team member A presents and narrates the video in Mandarin. It runs for about 13 min 27 s and includes on-screen Chinese subtitles.

| Start | Chapter | What to check |
|---|---|---|
| 00:00 | Two disks | A 4 B overwrite starts at offset zero. Both files still have the same length and bytes at the original location when the VM stops. |
| 01:00 | Service replacement | Four user processes communicate over IPC. At 01:38, follow a block service restart and cold reads on xv6, ext2 and FAT32. |
| 02:30 | Lookup before creation | Why must the kernel repeat a lookup after the service exits? Check opcode 15 and the 21 invalid replies rejected on each architecture. [Lookup design](rc3-namespace.md) |
| 03:56 | From allocation to append | Compare application returns, service requests and device I/O. Follow a block allocation race and an append through the regular journal. |
| 05:22 | Confirming a write | Compare the receipt, return value and shared offset after an exit before commit, a lost write reply and a lost acknowledgement reply. [Integration tests](../../tests/integration/README.md) |
| 06:40 | Publishing in one sector | Check the 368 B limit for an in-block overwrite on the root volume. Publishing the receipt and redo data together cuts typical device writes from six to three. [Test conditions](../../tests/inline_redo/README.md) |
| 07:59 | Clearing stale records | A second stop must not let an old record overwrite the later `LATE` write. At 08:41, compare regression coverage and file model tests. [Results](../../tests/evidence/proj7-rc3/README.md) |
| 09:23 | Reclaiming space and counting writes | Both architectures reclaim 39 clusters after a FAT32 interruption at step 951. At 10:01, compare device requests and two-client throughput. |
| 10:49 | Six paired rounds | Compare Beihang, RC2 and RC3. The median two-client LoongArch gap to Beihang is −0.09%, with no consistent lead. [Timing samples](../../tests/evidence/proj7-small-write-rc3/README.md) |
| 12:09 | Review and conclusions | At 12:19, inspect the missed lookup in the original checker. See the reboot results at 12:48 and the [container commands](../../README.md#快速开始) at 13:15. |

Scripts drove the terminal sessions. The three-volume copy, file service exit and FAT32 recovery show QEMU runs with some waiting time removed. The short overwrite recovery and performance comparisons use saved snapshots and timing samples. The recording used export `7948254`. Its tested commit `bf3c630` and production source tree `75c7416e` match the last two lines of this package’s [VERSION](../../VERSION).
