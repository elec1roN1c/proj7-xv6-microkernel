# 来源与许可证说明

## 基线

项目基于北航 HandsoMeOS 提交 `41290d31543e3e092c146d0bfd266f3ea16b30ce`。该版本已包含 xv6、ext2、FAT32、VFS、HAL、RISC-V 与 LoongArch 支持。继承代码和在其基础上的改动保留原有许可证与版权声明。

基线中的 MIT xv6 代码见 [src/LICENSE](../../src/LICENSE)。基线项目新增部分的许可证见 [根目录 LICENSE](../../LICENSE)。基线已包含的 LoongArch 移植及第三方来源，见 [北航基线的来源说明](https://gitlab.eduxiji.net/educg-group-48534-3136859/T2026100069911110-2748/-/blob/41290d31543e3e092c146d0bfd266f3ea16b30ce/docs/contest/compliance.md)。

## 测例

官方 VFS 测例来源和固定版本见 [VFS_TESTS_PIN](../../tests/VFS_TESTS_PIN.txt)。其中脚本与 hello.c 按基线原样保留，test1.c 和 test2.c 的基线版本曾去除中文注释并规范化行尾。其他测试的来源和修改可由提交历史与 [源码差异](../../submit/proj7-final/source.diff) 核对。

## 本项目改动

用户态服务、代理、IPC、收据恢复、测试与文档的改动见 [技术报告](proj7-final-report.md)。新增代码含 AI 参与内容，具体范围见 [AI 使用说明](ai_usage.md)。差异行数包含迁移、测试适配和注释，不能直接视为原创代码行数。

提交前请核对第三方许可证、赛题测例使用条件和赛事要求。对手项目只作为设计比较参照，相关引用见 [实施方案](../proj7-plan.md)。
