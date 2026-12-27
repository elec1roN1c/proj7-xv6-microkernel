# 来源、修改边界与许可证

## 上游版本

| 来源 | 取用范围与本项目改动 | 核对位置 |
|---|---|---|
| [MIT xv6-riscv rev5](https://github.com/mit-pdos/xv6-riscv/tree/7d7adbb1b0acbd67c9766a20d0f9900fef2789fa) | 调度、内存、进程、文件系统、日志、用户程序和上游测试的起点。通过北航版本继承 | [原版权与 MIT 许可证](../../src/LICENSE) |
| [北京航空航天大学颜值爆表队 HandsoMeOS](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/tree/41290d31543e3e092c146d0bfd266f3ea16b30ce) | 实际开发基线。已有 VFS、HAL、ext2、FAT32、镜像工具、双架构和测试脚本。改动采用独立服务、IPC、日志收据和受约束的提交接口 | [根目录 BSD-2-Clause](../../LICENSE)、[上游说明](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/blob/41290d31543e3e092c146d0bfd266f3ea16b30ce/docs/contest/compliance.md) |
| [SKT-CPUOS/xv6-loongarch-exp](https://github.com/SKT-CPUOS/xv6-loongarch-exp) | 北航移植层的上游，原有地址转换、平台、中断与 PCI 支持在 `src/kernel/arch/loongarch`。本次调整用户态服务相关的中断、时钟和设备路径 | 上游来源表归为 xv6 系 MIT 代码 |
| [xv6-extend-vfs 测例](https://github.com/yanjun-wen/xv6-extend-vfs/tree/21a6ac6805e3f7309da5576423eb4feb0efc8566/tests) | 固定测试输入与程序，沿用北航已引入版本。本轮没有修改这些测试程序 | [版本和处理记录](../../tests/VFS_TESTS_PIN.txt)、[GPL 第 3 版全文](../../LICENSES/GPL-3.0.txt) |

北航来源表中声明原技术文档、汇报幻灯片和视频说明使用 CC BY-SA 4.0。历史文件以原队伍的署名和许可为准。[北航原始 README](../../README.buaa.md) 及目录内历史文档保留作追溯。北航演示视频与幻灯片不计入本队成果，也不放入本队导出的提交包。原始版权声明与上游许可证随源代码保留。

## 修改边界

- 以北航提交 `41290d31543e3e092c146d0bfd266f3ea16b30ce` 的 `src` 为唯一代码差异起点。[目录来源说明](../../src/NOTICE.md)与相关文件头说明改编关系。直接迁移的格式、设备队列协议和目录语义来自既有工程。新增服务边界、交接、确认和取证机制见[技术报告](proj7-final-report.md)。
- `src/tests/cmds.sh`、`src/tests/hello.c` 保留上游字节。`src/user/test1.c` 与 `test2.c` 的注释删减和行尾规范化已发生在北航基线。自该基线以来四份文件和 `src/user/usertests.c` 均无变更。故障探针在测试临时树中启用，普通发布内核不含这些探针。
- 对手项目用于分析设计取舍，比较所用的公开版本在报告中注明。未用对手自报数据代替本项目对照实验。AI 工具参与核心代码、测试与材料，见[使用记录](ai_usage.md)及[关键提示词](proj7-prompts.md)。差异行数不可直接视为个人原创工作量。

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

[区域赛技术方案第 2.2、3.1.2 和 3.2 节](https://gitlab.eduxiji.net/csc1/csc-os/os2026-regional/os2026-midwest-south-china-region/-/raw/main/2026年操作系统设计赛技术方案-中西部与华南区域赛-20261010.pdf#page=2)列出功能挑战赛道的提交、来源说明和后续公开要求。开发仓库与比赛提交副本分别管理。比赛页面要求公开比赛 GitLab，并将 master 分支归档到希冀。文档统一按赛区章程的 CC BY-SA 4.0 要求处理，原有作品的署名及授权保留。团队成员的贡献、第三方来源和发布授权需由作者本人核实。
