# 来源、修改边界与许可证

## 上游版本

| 来源 | 取用范围与本项目改动 | 核对位置 |
|---|---|---|
| [MIT xv6-riscv rev5](https://github.com/mit-pdos/xv6-riscv/tree/7d7adbb1b0acbd67c9766a20d0f9900fef2789fa) | 调度、内存、进程、文件系统、日志、用户程序和上游测试的起点。通过北航版本继承 | [原版权与 MIT 许可证](../../src/LICENSE) |
| [北京航空航天大学颜值爆表队 HandsoMeOS](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/tree/41290d31543e3e092c146d0bfd266f3ea16b30ce) | 实际开发基线。已有 VFS、HAL、ext2、FAT32、镜像工具、双架构和测试脚本。改动采用独立服务、IPC、日志收据和受约束的提交接口 | [根目录 BSD-2-Clause](../../LICENSE)、[上游说明](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/blob/41290d31543e3e092c146d0bfd266f3ea16b30ce/docs/contest/compliance.md) |
| [SKT-CPUOS/xv6-loongarch-exp](https://github.com/SKT-CPUOS/xv6-loongarch-exp) | 北航移植层的上游，原有地址转换、平台、中断与 PCI 支持在 `src/kernel/arch/loongarch`。本次调整用户态服务相关的中断、时钟和设备路径 | 上游来源表归为 xv6 系 MIT 代码 |
| [xv6-extend-vfs 测例](https://github.com/yanjun-wen/xv6-extend-vfs/tree/21a6ac6805e3f7309da5576423eb4feb0efc8566/tests) | 固定测试输入与程序，沿用北航已引入版本。本轮没有修改这些测试程序 | [版本和处理记录](../../tests/VFS_TESTS_PIN.txt)、[GPL 第 3 版全文](../../LICENSES/GPL-3.0.txt) |

北航来源表中声明原技术文档、汇报幻灯片和视频说明使用 CC BY-SA 4.0。历史文件以原队伍的署名和许可为准。[基线资料索引](../../README.buaa.md)列出原作者、许可证和上游固定版本的中英文原文。北航演示视频与幻灯片不计入本队成果，也不放入本队导出的提交包。原始版权声明与上游许可证随源代码保留。

## 修改边界

- 以北航提交 `41290d31543e3e092c146d0bfd266f3ea16b30ce` 的 `src` 为唯一代码差异起点。[目录来源说明](../../src/NOTICE.md)与相关文件头说明改编关系。直接迁移的格式、设备队列协议和目录语义来自既有工程。新增服务边界、交接、确认和取证机制见[技术报告](proj7-final-report.md)。
- `src/tests/cmds.sh`、`src/tests/hello.c` 保留上游字节。`src/user/test1.c` 与 `test2.c` 的注释删减和行尾规范化已发生在北航基线。自该基线以来四份文件和 `src/user/usertests.c` 均无变更。故障探针在测试临时树中启用，普通发布内核不含这些探针。
- [rev5 补测](../../tests/evidence/proj7-rev5-1227/README.md)使用北航基线 `xv6-riscv-src/` 中的 [MIT 原版测试驱动](../../tests/release/rev5/test-xv6.py)，随附[原作者与许可](../../tests/release/rev5/LICENSE)。该驱动和七个来宾程序的[对象标识](../../tests/release/rev5/inputs.git)已对照 MIT rev5 标签核对。工程内的 [src/test-xv6.py](../../src/test-xv6.py) 改过等待、输出判定和进程回收，结果分列。
- 对手项目用于分析设计取舍，比较所用的公开版本在报告中注明。未用对手自报数据代替本项目对照实验。AI 工具参与核心代码、测试与材料，见[使用记录](ai_usage.md)及[关键提示词](proj7-prompts.md)。差异行数不可直接视为个人原创工作量。
- RC2 阶段，dsh 补测[同值覆写](../../tests/evidence/proj7-same-write-1227/README.md)和 rev5，增加[服务链接检查](../../tests/evidence/proj7-roles-1227/README.md)，复算[历史配对样本](../../tests/evidence/proj7-pair-control-1227/README.md)，整理证据并修订报告。该阶段沿用生产树 `9ad1476b`。

### RC3 生产源码变更

用户指定优化方向，dsh 负责以下改动和自动验证。生产提交 `bf3c630` 对应[源码树 `75c7416e`](../../tests/evidence/proj7-rc3/version)。新结果见 [RC3 验收记录](../../tests/evidence/proj7-rc3/README.md)，成员历史记录见[人机分工](human-evidence.md)。

- **查名与来源。** 原有三卷目录格式沿用北航实现。[源码来源说明](../../src/NOTICE.md)所列 `kernel/fat32name.h` 是迁移前路径。RC3 的 [user/fat32lfn.h](../../src/user/fat32lfn.h) 在文件头保留北航来源与许可标识。[文件服务](../../src/user/svcfs.c#L1047)承担创建和硬链接时的目录查名，内核保留[父目录及回复校验](../../src/kernel/fs.c#L829)、挂载状态和最终提交。
- **短覆写与块传输。** 默认单槽配置为根卷已有数据块内、文件长度不变且不超过 368 字节的合格覆写增加[内联重做记录](../../src/kernel/fsredo.c#L43)，与收据在同一扇区发布。文件增长、较长写入和双槽配置沿用[普通日志路径](../../src/kernel/fswrite.c#L110)。[块服务](../../src/user/svcblock.c#L419)改用按 64 位字复制的缓冲区。[停机实验](../../tests/inline_redo/README.md)依赖同扇区原子写与设备完成顺序，未覆盖扇区撕裂或物理掉电。

## 核验

在有完整历史的克隆中执行。最后两条命令在独立索引中把补丁重建到基线上，再和当前源码逐项比较，工作目录不变。

```sh
set -eu
base=41290d31543e3e092c146d0bfd266f3ea16b30ce
git diff --exit-code "$base" HEAD -- src/tests src/user/test1.c src/user/test2.c src/user/usertests.c
echo 'beaeee570a619209c127f4e5d022f29e7dabed8f2f14d4cda20186abff0daaf1  src/user/usertests.c' | sha256sum -c -
export GIT_INDEX_FILE="$(mktemp -d)/rebuild"
git read-tree "$base"
git apply --cached submit/proj7-final/source.diff
git diff --cached --exit-code HEAD -- src
```

## 提交与公开

[区域赛技术方案第 2.2、3.1.2 和 3.2 节](https://gitlab.eduxiji.net/csc1/csc-os/os2026-regional/os2026-midwest-south-china-region/-/raw/main/2026年操作系统设计赛技术方案-中西部与华南区域赛-20261010.pdf#page=2)列出功能挑战赛道的提交、来源说明和后续公开要求。开发仓库与比赛提交副本分别管理。比赛页面要求公开比赛 GitLab，并将 master 分支归档到希冀。A 讲解并录制旁白，团队与 AI 协作制作视频。仓库 README 已列百度网盘分享链接。文档按赛区章程的 CC BY-SA 4.0 要求处理，保留原有署名及授权。团队成员的贡献、第三方来源和发布授权需由作者本人核实。本轮自动核验不代表成员签署声明或平台已归档。
