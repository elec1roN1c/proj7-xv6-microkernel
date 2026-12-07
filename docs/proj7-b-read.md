# xv6 根盘普通文件的用户态读取

本分支基于集成提交 `b1697e4`。普通应用 `open` 得到内核文件描述符后，`read()` 会把 xv6 根盘普通文件的 inode 编号、文件偏移和长度发给 `SVC_FS`。用户态 `svcfs` 读取超级块，定位磁盘 inode，解析直接或一级间接块，再通过现有 IPC 附件机制交回字节。 [内核入口](../src/kernel/file.c) · [用户态实现](../src/user/svcfs.c) · [基线磁盘格式](../src/kernel/fs.h)

内核新增只读块入口 `fs_read_block`。仅当前就绪的 `SVC_FS` 可以调用，且只能访问 xv6 根分区。它通过原有缓冲缓存提供一块数据，因此对于尚未刷盘的内核写入，服务也能读到缓存中的内容。服务拒绝普通进程发起的 IPC 读取请求。普通内核读取沿用原有 inode 锁，保证块映射、内容和 `dup` 共享的偏移在调用期间一致。服务退出时，内核等待替换进程并重试当前读取块。应用收到正常结果后，内核推进共享偏移。 [块入口](../src/kernel/block.c) · [服务监管](proj7-service-lifecycle.md)

## 测试

在装好对应工具链的仓库根目录运行。常规验收使用三核 QEMU。

```bash
bash tests/verify_a.sh riscv 3
bash tests/verify_a.sh loongarch 3
python3 tests/service/run_fs_inflight.py /tmp/proj7-fs-inflight
python3 tests/service/run_inflight.py /tmp/proj7-console-inflight-with-svcfs
python3 tests/journal/run.py riscv tests/journal/logs/riscv-read --service-recovery
python3 tests/journal/run.py loongarch tests/journal/logs/loongarch-read --service-recovery
unshare --user --map-root-user --pid --fork --mount-proc make verify-all
```

用例创建一个跨直接块和间接块的文件，重新打开后删除文件名，用原描述符读到最后一个直接块的中点。终止 `svcfs` 后，从 `dup` 得到的描述符发起一次跨块读取，检查来自两个块的数据。原描述符随后读到间接块剩余半块和 EOF，验证共享偏移。权限用例验证普通进程无法直接读取原始块，并检查服务拒绝携带有效普通文件 inode 与缓冲区的用户态 IPC 请求。 [来宾用例](../src/user/svctest.c)

两种架构均通过常规用例和在途故障用例。故障脚本在临时源码副本中替换 `sys_fs_read_block` 的返回段，在跨块读取拿到第一个间接数据块、尚未回复 IPC 时终止一次服务。另一组 RISC-V 对照关闭 `read_request()` 的成功回复，普通 `read()` 按预期失败，证明读请求经过服务。原有三个写入恢复窗口也在这版内核和两种架构上各复跑一轮。 [RISC-V 串口](../tests/evidence/proj7-b-read/riscv.txt) · [LoongArch 串口](../tests/evidence/proj7-b-read/loongarch.txt) · [在途脚本](../tests/service/run_fs_inflight.py) · [对照串口](../tests/evidence/proj7-b-read/riscv-reject.txt)

兼容性回归通过 22/22，RISC-V 和 LoongArch 的完整 `usertests` 各通过 69/69，控制台在途故障在两边复跑通过。全量回归与专项测试的生产源码一致。审查后调整的 `svctest` 用例和在途脚本已分别在两种架构跑过。 [全量输出](../tests/evidence/proj7-b-read/verify-all.txt) · [RISC-V 测试清单](../tests/evidence/proj7-b-read/riscv-usertests.txt) · [LoongArch 测试清单](../tests/evidence/proj7-b-read/loongarch-usertests.txt)

同配置下的热缓存顺序读耗时、五对原始样本和复跑命令见 [根盘读取性能对照](proj7-b-read-benchmark.md)。

## 剩余文件服务接口

目前 `open`、路径解析、目录、`exec`、写入、日志恢复和挂载仍由内核执行。ext2 与 FAT32 的读写继续走原 VFS 后端。持续故障时，读调用会等到替换服务就绪或调用进程被终止，恢复超时待设计。

`SVC_FS` 现有读协议以已锁定的 xv6 inode 为输入。B 下一次接入需要让文件身份在服务重启后仍可解析，并把 A 的 `READ/WRITE/STATUS/ACK` 接到同一服务。C 的块接口要约定设备标识和块号单位，现有 xv6 文件系统块为 1024 字节。用同一笔普通 `write()` 验收提交前、提交后未回复、ACK 未回复三个窗口，逐项核对返回值、共享偏移与重启读盘结果。再联测三后端、打开文件的删除语义和从挂载卷执行程序。 [A 文件代理契约](proj7-a.md) · [B 的磁盘回执实验](proj7-b-journal.md) · [团队分工与验收](proj7-plan.md)

本次用 Codex Desktop（GPT-6 系列，未提供精确构建号）辅助实现并测试根盘读取。用户指令为“你推的是独立的分支吗，不是把别人的给覆盖了把，如果是这样的话，那你继续做完把”。复用了团队现有的服务注册、IPC 和监管接口，以及 xv6 的磁盘格式。新增实现、测例和说明由 Codex 起草。参赛队员的人工修改与复验记录待实际发生后补充。
