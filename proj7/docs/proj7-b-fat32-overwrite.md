# FAT32 已有范围覆写与服务退出验证

[任务 #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 的第一步从主线 `490ce24` 开始，生产候选 `062b2fc56dda0a1a6533325800b94104d4524dbe`。两种架构均使用 3 核 QEMU。[两张 42 行表、普通与观测内核串口、故障与旧版对照](../tests/evidence/proj7-b-fat32-overwrite/)

应用把 `seedDATA` 的前四字节改成 `NEXT`。文件服务 PID 6 收到应用 PID 10 发出的操作 17926，目标为设备 3 的块 1041、块内偏移 512。随后 PID 6 收到块服务 PID 5 对同一块写入的成功回复。应用返回 4，别名从共享偏移 4 读到 `DATA` 和 EOF。同盘重启读到 `NEXTDATA` 和 EOF。每个映射写请求前的 `route token` 是本次启动内的内核 IPC 标识。

写门内按 inode 锁保护的 FAT 链映射拆分请求。每段同时受簇和 1 KiB 设备块边界限制。交错分配两个文件后，在偏移 509 写入 `BOUNDARY`，两段分别落到 1042+509 和 1043+0，长度 3 和 5。重启后别名跨三个簇读取 522 字节，再读尾部 9 字节和 EOF。另核对相邻文件首簇未变。后段失败时向应用返回已完成的前缀长度，跨段没有整笔原子性。

| 文件服务退出点 | 起始偏移 | 返回 | 别名偏移与余下内容 | 同盘重启 |
|---|---:|---:|---|---|
| 正常 | 0 | 4 | 4，DATA | NEXTDATA |
| 写入口前 | 1 | -1 | 1，eedDATA | seedDATA |
| 设备确认后、回复前 | 2 | 4 | 6，TA | seNEXTTA |

每次实际送达后只接受一次原请求快照。内核等待已进入的操作结束，按内存结果结算，只有明确未送达才重试。映射写共用 ext2 的受限入口，按操作码绑定设备。FAT32 已有范围覆写只更新数据块，分配、扩展和目录项仍由内核处理。该路径没有根盘的跨启动持久收据。文件服务退出测试与整机掉电恢复分开计。

在本分支根目录用 Python 3.12 执行，输出目录须尚不存在。将架构替换为 loongarch 再跑一次。

```sh
arch=riscv
out=$(mktemp -d)
python3 tests/backend_route/run.py 062b2fc "$out/files" --arch "$arch"
python3 tests/service/check_ext2_read_route.py "$out/files"
python3 tests/service/check_fat32_read_route.py "$out/files"
python3 tests/service/check_overwrite_route.py "$out/files"
python3 tests/ext2_overwrite/run.py "$arch" 062b2fc "$out/fat" --backend fat32
python3 tests/ext2_overwrite/run.py "$arch" 062b2fc "$out/ext"
```

预期两个覆写检查和 FAT32 跨簇检查均输出 PASS，两个故障实验各有四个 PASS。旧版 `490ce24` 在普通应用仍能成功，但覆写检查以 `fat32 overwrite lacks matched token, receipt and target write` 拒绝它。旧版片段见 `old-riscv`。串口文本只删掉了最后一个 shell 提示符后的空格。

本次复查还补齐根盘宿主测试的块写依赖，误走挂载盘路径将直接失败。FAT32 判定器对照 CSV、应用身份、跨簇位置和尾读。两架构在独立导出目录分别执行 11 项兼容性目标及 make run、块服务、文件服务和完整 usertests。各 11/11、两服务通过、各 69/69。完整测试的清理命令仅作用于各自会话。[回归记录](../tests/evidence/proj7-b-fat32-overwrite/regression.txt)

代码、测试、记录整理使用 Codex 辅助。队友复验以任务单为准。
