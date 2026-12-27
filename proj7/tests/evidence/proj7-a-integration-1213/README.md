# 12 月 13 日双架构集成记录

受测生产源码树为 `a28d23efcfb73b049dc1230a70acc737340548d8`。主线 `b88b9d2` 与加入总集成脚本后的 `6034be8` 使用同一棵 src 树。开发容器为 `proj7-xv6-dev:baseline`。两个架构的专项采用三核 QEMU。

| 复核项 | RISC-V | LoongArch |
| --- | --- | --- |
| 基线与挂载套件 | 11/11 | 11/11 |
| 完整 usertests | 69/69 | 69/69 |
| 块服务及在途故障 | blkfault 通过，读写共 8/8 | blkfault 通过，读写共 8/8 |
| 启动门、服务和 IPC | 通过 | 通过 |
| 代理重复用例 | 20/20 | 20/20 |
| 普通文件路由 | [42 行](riscv-files.csv)，7 项缺文件服务接收 | [42 行](loongarch-files.csv)，7 项缺文件服务接收 |
| ELF 启动及换代 | [7 行](riscv-exec.csv) | [7 行](loongarch-exec.csv) |
| 根盘文件服务退出与盘面核实 | 3/3 | 3/3 |
| 日志写入期间块服务退出 | 3/3 和无故障对照 | 3/3 和无故障对照 |
| 控制台发送中途退出、文件读取中途退出 | 两项均通过 | 两项均通过 |

**未覆盖的功能**　三个卷的创建、首次写入和 FAT32 覆写在每个架构共 7 项，应用成功但未观察到对应文件服务接收。控制台发送测试观测到仅有一次部分输出，原写入返回错误，新代能继续输出。此用例不验证输入等待、完整字节无损或持续调度。详见 [B #17](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/17) 和 [C #11](https://github.com/elec1roN1c/proj7-xv6-microkernel/issues/11#issuecomment-7671615656)。

**如何复核**　下载 [串口、运行结果与核验脚本](serial.tar.gz) 并解压至空目录。归档 SHA-256 为 `0308cb596c1dabe80eceed31fafce3d531834f62c38d77ce85ff23ff91ab8164`。执行 `python3 verifyreg.py rc-` 验证回归分组退出码、22 项结果、blkfault 与每条用户测试。

- `rc-first-*`、`rc-second-*`、`rc-user-*` 是从 b88b9d2 分别导出的独立目录，按 tests/run_all.sh 同一组目标拆分运行，另跑块服务及完整用户测试。本轮没有以单次 make verify-all 计时。
- `out/rc-verify-*` 是 A 专项，`out/rc-inflight-0`、`1`、`2` 依次对应控制台发送、块设备和文件读取。在旧版 b4ccb16 上的 RISC-V 负对照按预期失败，见 `out/rc-negative.log`。
- `out/stage-架构.txt` 为仅含 6034be8 一个提交的浅克隆实跑记录。进入同名目录查看 root、files、exec、ext2、block。前一轮 b88b9d2 使用独立提取的测试工具，结果见 `out/suite-架构.txt`。两种运行方式的普通文件表和 ELF 表逐字节相同。
- `out/stage-架构/root/observed/run.log` 记录写入已提交且回复未达，before 与 ack 分别记录提交前和确认后。盘面判定器直接读取中断镜像与重启镜像，结果在对应 txt 内。归档省略磁盘镜像和编译产物，可按[集成命令](../../integration/README.md)重新生成。

本轮为两个架构各一次集成验收。以往多轮压力样本另见 [FIFO 与 120 次 ELF 换代](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/98c9cb380c5b890f3a59b455ae36e346e3af717c/tests/evidence/proj7-a-fifo-recheck/README.md)，未累加到本表。
