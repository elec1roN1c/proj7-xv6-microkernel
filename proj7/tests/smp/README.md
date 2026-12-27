# smp

[中文](README.md) | [English](README.en.md)

## 目的

在多核（CPUS=3）下对两个文件系统后端施加真实并发压力，验证后端分配器串行化（C1 修复）、fat32 链漫游缓存和卸载生命周期的正确性。

## 覆盖点

- ext2 与 fat32 各一组三路并发：两个后台 `bigfile` + 一个前台`bigfile` 同时写 1 MiB 文件，随后逐一 `verify` 逐字节校验。
- `stressfs` 在每个挂载点内运行（4 写 1 读的并发创建/写/删）。
- `umountstress` 先验证打开文件使卸载 busy，再以 4 个子进程交错执行路径 lookup 与反复 `mount/umount`。
- 修复前基线：fat32 段在本场景下确定性挂死（C1 红灯实证）。

## 关键断言

- expect：两种挂载成功串；`bigfile: ok`（keep/full/verify 全序列）；`stressfs starting` ×2；`UMOUNT_STRESS_OK`；`SMP_DONE`。
- reject：`panic:`、`kerneltrap`、`mount: failed`、`bigfile: FAIL`、`umountstress: FAIL`、`cannot`。
- runner 使用 `--cpus 3 --prompt-wait --step-wait 0.01 --cmd-timeout 600`；后台写入间仅保留 10 ms 以维持重叠，每组三路写入仅统计本组的新输出。须收到三次提示符和两次 keep 成功记录，输出静默后再继续。允许最后一次提示符早于后台完成消息。全程另要求 keep、full、verify 分别成功 4、2、4 次。用 `python3 tests/runner/test_prompt.py` 检查消息顺序与缺失情况。

## 运行时间

用户态块服务构建（`SVC_BLOCK`）下，三个并发 1 MiB FAT32 写约需 300 秒：
`bigfile` 每次 512 B、FAT32 簇 512 B，约 5.6 万次 1 KiB 块请求。单命令超时
因此设为 600 秒。这是 IPC 隔离的已知代价；基线内核驱动在同一负载下远快，
但正确性断言相同。性能对照单独报告，不把该超时当作无开销。

## 关联

- C1（后端分配器 SMP 竞争修复）；fat32 链漫游 O(n²)→O(n) 修复；卸载与路径遍历并发；赛题“系统运行稳定”。
