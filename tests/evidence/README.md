# 测试证据与历史对照

[中文](README.md) | [English](README.en.md)

**Dedsec RC3**　请先查看[双架构回归、总集成、故障与文件模型](proj7-rc3/README.md)、[短覆写的三版本测量](proj7-small-write-rc3/README.md)和[内联重做与停机恢复](../inline_redo/README.md)。各子目录的实验仅对应其标注的版本。

## 北航原始记录

本目录顶层的 21 份记录来自北京航空航天大学颜值爆表队 HandsoMeOS 固定版本 [`41290d3`](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/blob/41290d31543e3e092c146d0bfd266f3ea16b30ce/tests/evidence/README.md)，内容和文件名保持原样。以下北航记录与 RC3 的 30 组回归及性能测量分别统计。`make verify-all` 可重新执行双架构功能回归和完整 usertests，但不会自动覆盖本目录。fsck 与性能数据使用下方独立命令复核。

## 内容

- `run_all.txt` — 全量回归汇总（11 个测试点 × 2 个架构 = 22 项执行）
- `usertests-full-riscv.txt` — RISC-V 完整 usertests 原始输出（不带 -q，含 6 项慢测试）
- `usertests-full-loongarch.txt` — LoongArch64 完整 usertests 原始输出
- `smp-riscv.txt` / `smp-loongarch.txt` — CPUS=3 并发压测原始输出（ext2/fat32 三路并发大文件写入 + 校验 + stressfs + lookup/mount/umount 竞态）
- `error-riscv.txt` / `error-loongarch.txt` — 本轮挂载冲突与错误路径原始 QEMU 输出
- `semantics-riscv.txt` / `semantics-loongarch.txt` — 本轮跨后端 ELF 执行、挂载点 `..`、链接、unlink-open、安全卸载与重挂载原始 QEMU 输出
- `mount-lifecycle-riscv.txt` / `mount-lifecycle-loongarch.txt` — 失败回滚、嵌套挂载、挂载点保护与下层恢复
- `remount-io-riscv.txt` / `remount-io-loongarch.txt` — 双后端 1 MiB 多轮重挂载与逐字节复验
- `mount-storm-riscv.txt` / `mount-storm-loongarch.txt` — CPUS=3 双后端挂卸载风暴原始输出
- `e2fsck-final.txt` — 最终 ext2 测试镜像的 `e2fsck -fn` 五阶段只读检查
- `bench-riscv.txt` — 本轮 P0 修复前采集的 RISC-V vfsbench 三后端历史基准，不代表最终源码性能
- `bench-loongarch.txt` — 文件名保留用于审计，但内容实际为误采集的 RISC-V 记录，不得作为 LoongArch 性能证据；需重新采集
- `bench-rev5-baseline.txt` — 与上述历史记录配套的原版 rev5 同负载对照
- `bench-fat32-before-opts.txt` / `bench-fat32-nextfree-only.txt` — 本轮 P0 修复前的 fat32 分配/漫游优化前与中间态对照

## 功能回归复现

```sh
make verify-all
```

或分步：

```sh
bash tests/check_env.sh
bash tests/run_all.sh
bash tests/full_usertests.sh riscv
bash tests/full_usertests.sh loongarch
make smp && make run
make loongarch_smp && make run
```

上述单项运行的原始 QEMU 日志写入 `tests/<case>/logs/`。确认结果后再归档到本目录，避免把失败或中断的运行覆盖为最终证据。

ext2 镜像只读一致性检查：

```sh
e2fsck -fn src/ext2.img
```

历史负载与命令见[北航原性能说明](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/blob/41290d31543e3e092c146d0bfd266f3ea16b30ce/docs/contest/performance.md)。`make verify-all` 不执行 `vfsbench`。
