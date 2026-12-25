# proj7 交付入口

- [技术报告](../../docs/contest/proj7-final-report.md)
- [答辩演示页](答辩演示.html) · [打印版 PDF](答辩演示.pdf)
- [视频录制脚本](../../docs/contest/proj7-recording-script.md)
- [AI 使用说明](../../docs/contest/ai_usage.md)
- [第三方来源与许可证](../../docs/contest/compliance.md)
- [双架构验收入口](../../tests/integration/README.md)
- [源码差异](source.diff)

演示页可用浏览器打开，用左右方向键翻页，也可通过浏览器打印为 PDF。演示视频需由队员实际录制。仓库根目录 `submit/` 下原有的幻灯片和视频是北航基线的历史材料，不作为本项目最终提交内容。

`source.diff` 是相对北航 `41290d3` 的完整 `src/` 差异。用含该提交的仓库执行 `git diff --binary --full-index 41290d3 HEAD -- src > source.diff` 可重新生成。使用前在对应基线检出中执行 `git apply --check`。正式提交时请按平台要求导出指定格式，核对最终版本号并填写队员信息。
