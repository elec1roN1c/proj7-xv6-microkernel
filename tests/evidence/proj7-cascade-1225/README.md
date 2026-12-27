# 一次写入，四次服务接替

固定版本 `f680af8614056be008b70abeb7cba1808d7b55fd`。`src` 树 `2f631d248f5e82a19f179d778ca4ffb45dbe42a1`。三核 QEMU，默认单槽收据，临时测试内核在确定时点暂停、退出。两次冷启动均用同版本无探针内核。每架构独立构建一次，每轮新镜像。40 轮共 80 次冷启动。只计入同一个来宾内的业务 ID，不能将 40 次从相同初始盘启动的 ID 当作跨重启全局唯一。

| 架构 | 四次服务接替 | 业务请求发送次数，每轮 | 随机应答 | 冷启动 | 整个根分区比对 |
| --- | ---: | --- | ---: | ---: | ---: |
| RISC-V | 20/20 | WRITE × 1，STATUS × 2，ACK × 2 | 40 | 40 | 140 份 |
| LoongArch | 20/20 | WRITE × 1，STATUS × 2，ACK × 2 | 40 | 40 | 140 份 |

`dual.tar.xz` 保留测试驱动、编译和串口日志、挑战、每轮七份根分区。相同内容用 tar 硬链接去重，解包后请只读复核。SHA-256 为 `173c19409be1fc4b91e47caaf0035bd7bf94c3efd82913c302bcec6ff0006d85`。在 Linux 仓库根运行以下命令，目录放在支持硬链接的文件系统中。

```sh
d=$(mktemp -d)
python3 -m tarfile --filter data -e tests/evidence/proj7-cascade-1225/dual.tar.xz "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/file_block_handoff/audit_cascade.py "$d"/*/run-*
python3 tests/file_block_handoff/test_cascade.py "$d"/*/run-01
```

完整重跑和边界见[实验说明](../../file_block_handoff/README.md)。每次现场只证明这类故障下的一次覆写，提交成功发生在应用收到返回值之前。
