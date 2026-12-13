# 三后端创建、首写与重启验证

[任务 #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 第二步基于 [PR #19](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/19) 的 `adafbea`。生产代码为 `a38df7bc38d6837c512367a5c455d385dd73943a`。请从本分支最终检出运行测试，使用下方 SHA 固定生产代码。

[RISC-V 表](../tests/evidence/proj7-b-create-first-write/riscv/routes.csv) · [LoongArch 表](../tests/evidence/proj7-b-create-first-write/loongarch/routes.csv) · [旧版对照](../tests/evidence/proj7-b-create-first-write/old-riscv/routes.csv) · [回归输出](../tests/evidence/proj7-b-create-first-write/regression.txt)

## 应用执行与服务接收

普通应用用 `open(O_CREATE)` 新建文件，写入 `seedDATA`，关闭重开，读到 8 字节后返回 EOF。另用一份独立镜像，在挂载目录下用相对路径创建，确认零长度写入不推进偏移，首写 8 字节后别名读到 EOF。在任何覆写发生前重启，读回 `seedDATA`。原测试盘继续验证覆写四字节、别名读到 `DATA`、重启后读到 `NEXTDATA` 和 EOF。

两种架构的文件服务 PID 均为 6，块服务 PID 均为 5。下表是新盘上服务进程发起、块服务成功回复的目标卷写入次数，重复写同一块也计数。

| 后端 | 应用 PID | 目标设备 | 创建 17927 | 首写 17928 | 内核完成的工作 |
|---|---:|---:|---:|---:|---|
| xv6 | 8 | 1 | 6 | 8 | 分配 inode，链接目录项，分配数据块，更新位图、大小和日志 |
| ext2 | 10 | 2 | 5 | 6 | 分配 inode 与数据块，更新目录、位图、组描述符、超级块和 inode |
| FAT32 | 10 | 3 | 4 | 2 | 创建时分配首簇、清零并写 FAT 副本和目录项，首写更新数据与目录项大小 |

内核在调用者的当前目录解析父路径，并持有父目录引用。等待文件服务时已释放日志预留和 inode 锁。文件服务收到带内核标记的请求，核对设备、编号与长度，调用现有受限写入口。入口把原始名称或字节快照与这次 IPC 绑定。创建后交回同一个 inode 的引用，调用者安装描述符，不按路径重新查找。已有文件的 O_CREATE 沿用原有打开语义，O_TRUNC 在描述符分配成功后执行。

创建和首写均由服务在内核入口中执行独占事务。根盘在 end_op 内提交并安装日志，挂载卷的同步块写在各自后端调用 bwrite 时完成。缓存命中的重开、读取可以没有块 I/O。首写范围是普通空文件从偏移零开始的首个非空片段，最多 1024 字节。更长写入的剩余部分沿用内核 VFS 循环。目录创建、设备节点、后续扩展、元数据分配和日志仍在内核。创建、首写和挂载卷覆写没有跨启动结果收据。根盘原有块写协议保留 WRITE、STATUS 和 ACK。

## 服务退出与复查

每种架构在每个卷上让文件服务依次退出四次。创建入口前退出，open 返回 -1，路径不存在。创建完成后回复前退出，open 获得有效描述符。首写入口前退出，write 返回 -1，文件大小仍为零。别名再次写入，完成后回复前退出，write 返回 8，原描述符读到 EOF。正常内核同盘冷启动读回完整内容。共 24 次服务退出，串口记录请求标识与替换 PID。只在明确尚未送达时自动重试。这里的故障发生在文件服务进程，未模拟写盘途中整机断电。

复查还修复了根盘宿主测试的链接问题，核对了 ext2 EOF 的串口和全部计数，FAT32 跨簇偏移和相邻文件内容。两架构都复跑了根盘三个恢复窗口、exec 装载和服务替换、文件与块服务换代、ext2 和 FAT32 覆写退出。每个架构目录的 integration.txt 保存集成输出。独立导出运行兼容性目标与 make run 共 22/22，块服务与文件服务均通过，完整 usertests 各 69/69。测试进程按独立会话清理。

## 复跑

在本分支根目录使用 Python 3.12。先运行 riscv，再改为 loongarch。

```sh
arch=riscv
out=$(mktemp -d)
python3 tests/backend_route/run.py a38df7b "$out/files" --arch "$arch" --create-exits
python3 tests/integration/run.py "$arch" a38df7b "$out/integration"
python3 tests/ext2_overwrite/run.py "$arch" a38df7b "$out/fat" --backend fat32
```

预期每卷均有 CREATE and FIRST_WRITE exits PASS、create PASS、first-write PASS、seedDATA 与 EOF 复验。集成检查和四个 FAT32 覆写场景均通过。每架构 42 行，另存首写单独重启与服务退出串口。串口只去掉末尾 shell 提示符后的空格。

旧版 `adafbea` 在六个阶段的应用结果均正确，文件服务接收栏均为空。下方命令预期以 `xv6 create missing SVC_FS delivery` 拒绝旧版。

```sh
python3 tests/service/check_create_route.py tests/evidence/proj7-b-create-first-write/old-riscv
```

代码、测试与文档使用 Codex 辅助。A 的独立复验记录见任务单。
