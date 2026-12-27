# 代码来源

本目录以[北航颜值爆表队的 HandsoMeOS](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/tree/41290d31543e3e092c146d0bfd266f3ea16b30ce)为基线。该版本已含双架构、VFS、HAL、三种文件系统、各自的初始镜像和测试。本项目对这些源码的修改见[可应用的差异文件](../submit/proj7-final/source.diff)。文件头的短提交号均指该固定上游版本。

- MIT xv6 的原始代码来自 [xv6-riscv rev5](https://github.com/mit-pdos/xv6-riscv/releases/tag/xv6-riscv-rev5)，保留 [MIT 许可证及作者声明](LICENSE)。
- `kernel/arch/loongarch` 由北航项目在 [xv6-loongarch-exp](https://github.com/SKT-CPUOS/xv6-loongarch-exp) 基础上移植和修改。VFS、HAL、ext2、FAT32、镜像工具等北航增量见[根目录许可证](../LICENSE)与[北航来源表](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/blob/41290d31543e3e092c146d0bfd266f3ea16b30ce/docs/contest/compliance.md)。
- `user/test1.c`、`user/test2.c`、`tests/hello.c` 和 `tests/cmds.sh` 随基线引入，来自 [xv6-extend-vfs 的固定版本](https://github.com/yanjun-wen/xv6-extend-vfs/tree/21a6ac6805e3f7309da5576423eb4feb0efc8566/tests)。保留[版本与处理记录](../tests/VFS_TESTS_PIN.txt)及[上游 GPL 第三版文本](../LICENSES/GPL-3.0.txt)。这四个文件和 `user/usertests.c` 保持基线字节，避免改变评测输入。
- `user/svcfs.c` 与 `kernel/fat32name.h` 继承三卷格式与名称语义。`user/svcblock.c` 和 `user/svcconsole.c` 继承原有设备协议与控制台行为。新增的服务装载、IPC、服务代理、换代恢复和写入收据在这些基础上实现。详见[来源清单](../docs/contest/compliance.md)与[AI 使用记录](../docs/contest/ai_usage.md)。
