# #17 合并后的文件服务验收

受测提交 `317eafe9b36889fd4f49fb24c5d67688ef478528` 和 [A 复验的 da80eea](../proj7-a-integration-1214/README.md) 共享源码树 `995d1635e1c59898201fa0b57287279aaa148c62`。本次修改测试入口和判定条件，生产源码相同。

## 旧版本为什么会通过

固定生产提交 `adafbea`，三个卷都能创建文件、写入并读回，但创建与首写均由内核处理。[42 行表](pre-create.csv) 中这 6 项有设备写入，`fs_received` 为空。旧总入口打印 6 条提示后返回 0。新入口用同一份表和串口验证请求、设备和回复，发现首个缺项就返回 1。[两次输出节选](pre-create.txt)

## 合并版复跑

| 检查 | [RISC-V](riscv.txt) | [LoongArch](loongarch.txt) |
| --- | --- | --- |
| 文件表与 A 的 12 月 14 日归档逐字节比较 | [42 行一致](../proj7-a-integration-1214/riscv-files.csv) | [42 行一致](../proj7-a-integration-1214/loongarch-files.csv) |
| 创建、首写各在执行前和完成后未回复时退出 | 12/12 | 12/12 |
| ext2、FAT32 各跑两个正常对照和两个退出窗口 | 8/8 | 8/8 |
| 根盘收据、块服务换代 | 各 3 个窗口通过 | 各 3 个窗口通过 |
| ELF 启动、冷读与换代 | 7/7 | 7/7 |

[分组回归](regression.txt)按 `tests/run_all.sh` 的清单在独立目录运行 22 组，每组依次执行对应构建目标和 `make run`。两端的块服务、控制台专项和完整 usertests 另跑，完整测试各 69/69。各组并行运行时隔离镜像和进程，耗时单位为秒。集成输出省略临时目录所在的 Logs 行。

## 复现

在本分支检出中执行[集成命令](../../integration/README.md)，把受测提交固定为 `317eafe`。两个负对照分别使用 `adafbea` 和 `b4ccb16`。可用 `python3 tests/backend_route/test_create_exits.py` 回放 #20 留存的 6 份换代串口，并验证拒绝缺失交接、进程号不连续、调用者错误、读到旧代和复用旧 PID 的记录。

RISC-V 的 [GCC 11.1 结果](riscv-exec-gcc11.csv)中，`/go` 的装载总量为 2753 字节。换用 Ubuntu 24.04 的 GCC 13.2 和 binutils 2.42，保持源码和测试脚本相同，得到 2801 字节，整张表和 [A 的记录](../proj7-a-integration-1214/riscv-exec.csv) 相同。FAT32 的最后一段从 473 字节变为 512 字节加下一个簇的 9 字节，冷读多一次文件请求和一次设备读。判定器按本轮生成的 ELF 文件核对段长度。

```sh
set -eu
riscv64-unknown-elf-gcc --version
out=$(mktemp -d)
python3 tests/exec_route/run.py riscv 317eafe "$out/exec"
diff -u tests/evidence/proj7-a-integration-1214/riscv-exec.csv "$out/exec/routes.csv"
```
