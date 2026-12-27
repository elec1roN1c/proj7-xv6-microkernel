# Dedsec · proj7 · AI-assisted xv6 microkernel refactoring

[中文](README.md) · [Technical report](submit/proj7-final/技术报告.pdf) · [Offline demo](submit/proj7-final/index.html) · [Source changes](submit/proj7-final/source.diff)

**[Watch the demo on Baidu Netdisk](https://pan.baidu.com/s/1ah9EwgZ-B0Rz0Q0VNCsouA?pwd=bdpa)** · Access code `bdpa` · 13 min 27 s · Mandarin narration by team member A · Chinese subtitles

[Chapter index](docs/contest/video.md#english) · 01:38 Block service replacement and cold reads · 05:22 Lost replies · 10:49 Six performance rounds · 13:15 Reproduction commands

The starting point is [Beihang HandsoMeOS](README.buaa.md) at `41290d3`. The base already provided RISC-V and LoongArch, VFS, HAL, and three file systems. RC3 runs file, block and console services in separate processes. The kernel retains mount state, block caching, consistency checks and final commit. The [scope and license notes](docs/contest/compliance.md) detail these boundaries.

For offline checks, build the Docker image and mount the extracted project as described in [the quick start](README.md#快速开始). Run `bash tests/release/verify_delivery.sh /out/verify` inside the container with a fresh output path. [RC3 regression evidence](tests/evidence/proj7-rc3/README.md) and [raw performance samples](tests/evidence/proj7-small-write-rc3/README.md) are distinct from the RC2 control runs.

The team reports using DeepSeek Harness and Claude Code with DeepSeek-V4.1-Flash. Records also document claude code (deepseek-v4.1-flash), including autonomous design, core implementation, testing and iteration. See the [AI disclosure](docs/contest/ai_usage.md), [key prompts](docs/contest/proj7-prompts.md) and [team contributions](docs/contest/human-evidence.md). Technical documentation follows CC BY-SA 4.0, with upstream notices preserved.
