# 五块日志的发布顺序

比较 `ea82c57` 与 `10d9dce`。来宾连续写 13 个 1 KiB 图样块。最后一笔写入从直接块进入首次间接寻址，更新分配位图、间接表、数据、inode 和收据。设备请求次数来自 QEMU 的块设备计数。下表两个架构的结果相同。

| 阶段 | 旧版写请求 | 页内合并后 | 写入量 |
|---|---:|---:|---:|
| 重做区 | 5 | 2 | 5 KiB |
| 发布提交头 | 1 | 1 | 1 KiB |
| 写回原位置 | 5 | 5 | 5 KiB |
| 清空提交头与确认 | 2 | 2 | 2 KiB |
| 合计 | 13 | 10 | 13 KiB |

仅重做阶段减少 60% 的设备写请求，最后这笔完整事务减少约 23.1%。两者均未减少写入字节。旧版每架构停在写重做之前、全部暂存后、发布后和写回后 4 个位置。新版增加前 4 块已暂存、最后 1 块未发的时点。每个位置均复制暂停的模拟器磁盘，再用普通内核启动，合计 18 次冷启动。发布前只见 12 块，发布后均见 13 块。冷启动是从独立快照复读，不表示实机介质掉电验证。

离线审计重新构造预期根分区并逐字节比较，要求提交头在 5 个槽写完后才可见，已发布的五块能重演，启动后的头计数归零，最后一步只剩确认位变化。数据块和新索引块都需在位图占用，收据必须指向同一对象及偏移。

```sh
set -eu
p=tests/evidence/proj7-redo-1225/dual.tar.xz
echo "e2ca0e0e6aaa76871d7e045814844eaa6492d632f87657e66867ef901c34a96b  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
python3 tests/redo_growth/audit.py "$d"/{ea82c57,10d9dce}-{riscv,loongarch}
```

开发容器中用完整仓库重跑，下列命令使用 Bash。

```sh
set -eu
d=$(mktemp -d)
for r in ea82c57 10d9dce; do
  for a in riscv loongarch; do
    python3 tests/redo_growth/run.py "$a" "$r" "$d/$r-$a"
  done
done
```
