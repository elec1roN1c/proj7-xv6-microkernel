# proj7 评审导航

> **正式提交已归档。** [查看 RC3 定稿](https://github.com/elec1roN1c/proj7-xv6-microkernel/tree/dedsec-20261227-final) · [视频章节](https://github.com/elec1roN1c/proj7-xv6-microkernel/blob/dedsec-20261227-final/docs/contest/video.md) · [复核记录](submission-20261227.md)。本页下方保留归档前的研发资料。

| 评审内容 | 本队材料 |
|---|---|
| 项目核心设计、问题解决、创新与局限 | [技术报告](proj7-final-report.md) · [打印版](../../submit/proj7-final/技术报告.pdf) · [源码差异](../../submit/proj7-final/source.diff) |
| 运行展示与功能证据 | [快速启动](../../README.md#快速开始) · [双架构总集成](../../tests/evidence/proj7-orphan-1226/README.md) · [文件模型与逐核诊断](../../tests/evidence/proj7-model-1226/README.md) |
| 性能与可重复性 | [容量修正版与北航对照](../../tests/evidence/proj7-perf-geometry-1226/README.md) · [对齐追加](../../tests/evidence/proj7-append-perf-1225/README.md) · [重做合并](../../tests/evidence/proj7-redo-growth-1225/README.md) · [双客户端实测](../../tests/evidence/proj7-pair-speed-1225/README.md) |
| AI 参与、来源与成员记录 | [AI 使用说明](ai_usage.md) · [提示词](proj7-prompts.md) · [代码来源](compliance.md) · [A](../team-progress/a.md) · [B](../team-progress/b.md) · [C](../team-progress/c.md) |
| 演示、答辩和录制 | [交付入口](../../submit/proj7-final/README.md) · [录制脚本](proj7-recording-script.md) |

## 北航历史文档索引

下方原始索引来自 HandsoMeOS 的技术文档。历史测试、性能数据、视频说明及原团队的分工用于追溯起点。本项目更新过本目录的来源与 AI 记录，其余交付以页首表格为准。

[中文](README.md) | [English](README.en.md)

本目录收录面向赛题提交要求的文档，每篇对应官方文档大纲或提交要求中的具体条目。设计实质以 `../design.md` 为准，本目录不复述。

### 北航原始大纲与提交要求映射

| 官方要求 | 对应文档 |
|---|---|
| 系统测试情况 | `test_report.md`、`test_effects_ppt_outline.md`、`../../tests/MATRIX.md` |
| 遇到的主要问题和解决方法 | `problems.md` |
| 创新性分析 | `innovation.md` |
| 与类似项目的对比分析 | `comparison.md` |
| 性能分析 | `performance.md`（数据见 `../../tests/evidence/bench-*.txt`） |
| 演示视频脚本与分镜设计 | `video_script.md` |
| 分工和协作 | `collaboration.md` |
| 比赛收获 | `summary.md` |
| 非本队来源说明 | `compliance.md` |
| AI 工具使用声明 | `ai_usage.md` |
| 项目基线的版本锚定信息 | `baseline.md` |
| 锁规则与并发正确性 | `lock_order.md` |
