# 交付入口双架构演示复核

候选提交：`de183501742dfd5613302dbae8200949c8df7aa8`

在项目规定的 `proj7-xv6-dev:baseline` 开发容器中运行 `python3 tests/release/demo.py`。RISC-V 和 LoongArch 均完成以下流程：启动三个服务，创建并挂载 ext2、FAT32，跨三卷复制 `proj7`，替换块服务，冷启动后再次读取三个文件。

- RISC-V：live boot、块服务替换、cold boot 均通过
- LoongArch：live boot、块服务替换、cold boot 均通过
- [原始日志归档](release-demo.tar.gz)，SHA-256 `94b1ea7cba23435771f9a1d6ad931e256c0589c7d3227eafd48a03490cdbbb37`

宿主 Windows 环境没有 LoongArch 交叉工具链，直接运行会在编译阶段停止；该结果不计入项目验收。容器复核使用 README 约定的工具链并成功完成两架构流程。
