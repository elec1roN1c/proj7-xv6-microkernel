# 两种架构的内核和用户服务各自链接了什么

生产树 `9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd`，普通构建，四个服务和一个测试探针。两个架构各五份映像都通过核对。[原始输出](dual.txt)包含链接器原有的 RWX 警告。复测执行，未计入运行时回归。

在交付容器的工程根目录运行。脚本只向临时目录写入，不启动 QEMU。原测工具为 RISC-V GCC 13.2、LoongArch GCC 14.2 和两端 GNU binutils 2.42。

```bash
python3 -B tests/release/roles.py
```

| 角色 | 服务对象或映像中的证据 | 仍由内核承担 |
|---|---|---|
| 文件 | `scan_root`、`scan_ext2`、`scan_fat32` 和 `read_file` 在文件服务内。对象引用 `fs_read_block`、`fs_write_request` | 挂载、块缓存、日志和三卷最终提交 |
| 块设备 | 队列完成计数 `used_seen`、缓冲区 `bounce`，对象引用 `dev_kick`、`dev_wait`、`dev_ack` | 块请求代理、设备通知与中断分发。LoongArch 仍链接 PCI 初始化与通知 |
| 控制台 | `poll_rx`、`drain_output` 与行输入接口 | 早期及应急同步输出 |
| 监管 | `svc_event`、`pause`、`svc_restart` 三个引用 | 事件交付与实际重启机制 |

[核验程序](../../release/roles.py)先调用 [inspect.sh](../../release/inspect.sh)，逐字节确认嵌入位置和原始映像，并排除旧块驱动、旧数据回调和测试包装符号。正式服务 ELF 已去符号。程序用原对象文件重新链接一份省略 `-s` 的副本，借用 [footprint.py](../../release/footprint.py) 核对机器类型、入口和全部 LOAD 段的位置、权限、大小与内容。匹配后才读取副本的定义。每个服务都链接全部系统调用桩，因此实际引用单独从各角色的 `.o` 读取，再检查对应内核处理函数。

**反例。** 在两个独立临时副本中，一次只改一个调用。将 [块服务](../../../src/user/svcblock.c) 的 `dev_kick(DEV_BLOCK)` 换成 `dev_wait(DEV_BLOCK)`，或将 [监管服务](../../../src/user/svcsuper.c) 的 `svc_restart(role)` 换成 `svc_event()`。两端都能重新编译并通过旧映像检查，新增核验分别报缺少 `dev_kick` 和 `svc_restart` 引用。[四次判定](controls.txt)均来自静态检查，未运行这些变体。

符号检查只覆盖选定名称。工具链内联或重命名可能导致差异。符号存在不能证明特定请求走过某条路径，实际收件、块请求和磁盘结果另见[双架构运行记录](../proj7-acceptance-1226/README.md)。
