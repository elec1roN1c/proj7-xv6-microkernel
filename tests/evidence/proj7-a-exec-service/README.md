# A · 三后端 ELF 装载与服务换代

2026-12-13，生产提交 `d5f50c3`，测试提交 `9979e3e`，[#16 合入主线](https://github.com/elec1roN1c/proj7-xv6-microkernel/pull/16) 后为 `bd070f8`。三者的 src 树相同，均为 `a92dbfa02eafd8d3ad1973589c2696e3cf9b4b2e`。合并后从主线提交重新构建并复跑两架构 exec 专项。

| 架构 | /init 字节 | echo 每次装载字节 | 冷读完成数，根盘 / ext2 / FAT32 | 中断后重试 |
| --- | ---: | ---: | --- | --- |
| [RISC-V](exec-riscv.csv) | 2969 | 2785 | 4 / 4 / 4 | 3/3 |
| [LoongArch](exec-loongarch.csv) | 5044 | 4900 | 6 / 6 / 7 | 3/3 |

从普通内核写入程序，重启后检查原生执行，再用测试链接的观察器按 ELF 头、程序头、可装载段逐项核算读取长度。两架构依次看到 svcfs PID 6 → 14 → 16 → 18，同一段请求换代重收后输出正确。热缓存可使块完成为零。坏文件和缺失路径均被拒绝，后续根盘写读成功。旧主线 `b4ccb16` 两架构普通程序正常，测试均在 /init 检出缺少文件服务请求。

[普通文件 RISC-V](files-riscv.csv) 与 [LoongArch](files-loongarch.csv) 各 42 行。读取操作码 1、2、3 对应根盘、ext2、FAT32，17925 表示 ext2 覆写。创建、首写及 FAT32 覆写仍未在文件服务收到对应写请求。ELF 解析、路径查找、挂载卷块映射和虚拟内存管理仍在内核。

## 复现

开发容器 `proj7-xv6-dev:baseline`。在主线检出 `bd070f8`，以下使用全新输出目录。回归按 tests/run_all.sh 相同目标分为两组，块服务和完整用户测试另成一组，各架构独立源码目录。22/22、两架构 blkfault 通过，各 69 个 test 均为 OK。下列整体验收命令是串行复现入口。

```sh
make verify-all
for arch in riscv loongarch; do
  python3 tests/exec_route/run.py "$arch" HEAD "/tmp/elf-$arch"
  python3 tests/read_path/run.py "$arch" /tmp/read-"$arch"
  python3 tests/backend_route/run.py HEAD /tmp/route-"$arch" --arch "$arch"
  python3 tests/service/check_ext2_read_route.py /tmp/route-"$arch"
  python3 tests/service/check_fat32_read_route.py /tmp/route-"$arch"
  python3 tests/ext2_overwrite/run.py "$arch" HEAD /tmp/write-"$arch"
  python3 tests/file_block_handoff/run.py "$arch" HEAD /tmp/joint-"$arch"
  bash tests/service/run.sh "$arch"
  bash tests/service/run.sh "$arch" gate
done
python3 tests/service/run_fs_inflight.py /tmp/inflight
```

在 `a-fs-write-acceptance` 分支还可运行 `python3 tests/write_handoff/run.py riscv d5f50c3 /tmp/owner-riscv`，龙芯替换架构和输出目录。[原始串口、分组结果、负对照与核验脚本](serial.tar.gz) 只含文本证据。解压到空目录后执行 `python3 verifyreg.py` 核验回归结果。

AI 协作记录：按“继续推进我A的全部进度”，Codex 修改内核读路径、编写测试并实跑，依据串口与构建树核对结论。
