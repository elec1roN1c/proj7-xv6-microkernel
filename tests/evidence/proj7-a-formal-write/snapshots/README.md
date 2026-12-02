# 故障窗口磁盘快照

每种架构各五份 QEMU 原盘，以 gzip 压缩。清单中的大小和 SHA-256 均针对解压后的镜像，每份 73,351,168 字节。[十份快照的校验清单](images.csv)

| 文件名中的窗口 | 截取位置 | 当时的盘面 |
| --- | --- | --- |
| `ordinary-read-control-window` | 正式文件服务即将回复读取 | `/a-write` 为 `head` |
| `ordinary-observed-window` | 基线内核写入完成，应用还未通过别名追加 | `/a-write` 为 `headtail` |
| `experimental-before` | B 的实验写服务开始事务前 | `/b-data` 为 `head`，第一槽存上一笔收据 |
| `experimental-commit`、`experimental-ack` | 实验服务已提交，即将回复 WRITE 或 ACK | `/b-data` 为 `headtail`，第一槽存本笔收据，第二槽为空 |

同一架构的两个提交后窗口有相同的原盘散列，两次截取的 IPC 时点见各自串口。[普通读写停点](../window-snapshots.txt) · [实验服务请求号、收据与串口](../experimental-cuts/README.md)

在此目录运行以下命令可逐份验证原盘内容。需要启动快照时，先将选定文件解压至新目录，保留归档副本。

```bash
set -eu
tail -n +2 images.csv | tr -d '\r' | while IFS=, read -r archive bytes digest; do
  test "$(gzip -dc "$archive" | wc -c)" -eq "$bytes"
  actual=$(gzip -dc "$archive" | sha256sum)
  test "${actual%% *}" = "$digest"
  echo "$archive OK"
done
```
