# 三后端 exec 装载验收

当前检出要求 ext2 和 FAT32 的逻辑读分别为 op 4、5，按 ELF 段实际范围逐片验证。除 ext2 快照外，还保存冷启动前的 `elf.fat.gz` 和对应原始分区的 `elf.fat.sha256`。

在仓库根目录的开发容器内运行，输出目录须尚未创建。

```sh
for arch in riscv loongarch; do
  python3 tests/exec_route/run.py "$arch" HEAD "/tmp/exec-$arch"
done
```

脚本从目标提交提取 `src`，构建普通内核和仅在测试中链接观察器的内核。普通内核把同一份 echo 分别复制到根盘、ext2 和 FAT32，重启后逐个执行。观察器版本再次冷启动，检查 /init 和三份程序，并在每个后端的段读取中让 svcfs 在接收请求后、回复前退出一次。新 PID 必须接到同一请求，程序须打印指定参数。两种内核都须拒绝缺失路径和损坏文件，随后能在根盘创建、写入并读回文件。

`routes.csv` 的 reads 和 elf_bytes 按 ELF64 文件头、程序头和 PT_LOAD 的文件长度核算，剔除被中断的那一笔。它们不包含 BSS 或调试信息。block_reads 只计 svcfs 发出且收到成功回复的块读取。冷读必须有对应设备的完成记录，重试允许命中缓存。串口日志保留 PID、操作码、偏移和块号。脚本使用单个前台命令，观察器不适用于并发 exec 归因。

负对照可将 HEAD 换成 `b4ccb16`。普通内核仍能执行，但观察器应在 /init 报 `missing or wrong FS delivery`。

普通路径由 svcfs 解析。验收记录先核对每个目录分量的设备、名称、父节点、版本和接收方，再单独核对 ELF 头、程序头与装载段的偏移、大小和块读。只在真实段读取中注入中断。目录请求里内联的名称字节不参与读长度判断。表中的 reads 不重复计算被重试的那次读取，lookups 和 lookup_block_reads 单列目录开销。
