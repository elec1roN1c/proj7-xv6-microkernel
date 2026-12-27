# FAT32 回收一段连续簇要写几次盘

两种架构均用 QEMU 3 核、directsync 与 64 MiB FAT32 卷。受测生产提交为 [e4e7ec5](https://github.com/elec1roN1c/proj7-xv6-microkernel/commit/e4e7ec59b19afcc267dd5ac9372bfd8b5ebd20d7)，源码树 `d2f98ee4d2fe96c531447aff40afc13c80e3527e`。改动前为 `2dc6a57`。计时与写入轨迹分开运行。

## 实测结果

从持有一个只读描述符开始，执行删除，再关闭最后一个描述符。计数为完整的 1 KiB 设备请求，包含重复写。列中的加号分隔两步。

| 连续簇 | 新内核未标记卷 | 原实现标记卷 | 新实现标记卷 | RISC-V 两步总耗时变化 | LoongArch 两步总耗时变化 |
|---|---:|---:|---:|---:|---:|
| 1 | 1 + 4 | 3 + 4 | 2 + 3 | −24.79% | −15.77% |
| 2 | 1 + 6 | 3 + 7 | 2 + 3 | −44.64% | −44.10% |
| 8 | 1 + 18 | 3 + 25 | 2 + 3 | −78.63% | −80.50% |

[计数程序](../../fat_orphans/cost.py)逐写停机，按块号和内容重建两张 FAT。标记卷新旧实现之间，[计时程序](../../fat_orphans/latency.py)用同一应用和同一初始镜像，另用新内核更换主、备 OEM 字段作未标记对照。绑核 4、6、8、10、12、14，每轮由同一镜像重新引导，三条件排列各两轮。测试内核仅用硬件计数器替代 uptime，分别记录 unlink 和 close，每批结束才打印。按轮计算新旧两步合计之比减一，取 12 轮中位数。单独计量的 8 簇最后关闭分别下降 86.45% 和 87.19%。不跨架构比较计数器单位，也不从 12 轮推断 P99。

## 为什么还能恢复

1. [内核](../../../src/kernel/fat32.c)先把链头和目录位置写入第 15 块，再写删除标记。如果此时停机，仍有效的原名字会取消删除。下一次写回收记录会合入确认。若先复用目录槽，覆盖该槽前强制确认。
2. 只合并 FAT 链中实际相邻递增且位于同一 512 B 扇区的表项。仍有原删除意图且整链只有一段时，先清副表再清主表，最后清记录。主表尚在就能重读整段。主表头已为零时，[服务](../../../src/user/svcfs.c)只在原删除标记和副表零值都存在时承认已清理。
3. 多段或原意图已确认时，在清两张表前另存后继、段首和附加表项数。旧游标的附加数为零，仍代表一个簇。恢复前服务排除整段与活文件、目录及其他待清链的交叠。九簇分五段实测 18 笔，四簇分四段实测 15 笔。碎片越多，合并的收益越小。

## 故障与边界

- [原有切点](../../fat_orphans/run.py)每架构覆盖删除后追加 24 个、跨空洞写入 26 个、回收中再次中断 11 个。[新增切点](../../fat_orphans/runs.py)含单簇 5 个、整扇区 128 簇 5 个、跨 127/128 与 255/256 的五段链 18 个和反向碎片链 15 个。每架构共 104 个。新增场景逐次比对两份记录、两张 FAT 和 64 MiB 整卷的运行盘与冷启盘。
- 另在替换目录项第一次写出后立即断开。此时回收记录已解除对目录槽的依赖，普通内核重启后旧链释放，零长度新文件保留。六个异常记录均拒挂且整卷不变，含首尾空闲、内部却指向活动文件的范围。空闲合法范围对照可挂载。
- 两架构另复现种子 32817 第 951 步停机，恢复 39 个簇。257 个同级目录及最后一个子目录内文件的检查均通过。
- 仅项目标记卷启用。两份状态位于同一扇区。以上假设已完成的写按序生效，未覆盖任意创建中断、扇区撕裂、写缓存掉电丢失或重排。存在活动扩展游标时不要降级内核。

## 离线复核

在开发容器的工程根目录运行。归档含 1,535 份记录与散列清单。

```sh
set -eu
p=tests/evidence/proj7-fat-runs-1226/dual.tar.xz
echo "07750227986028e53d7bbe1ab5dc35b5edb6dbc0a37ef930cdc075cec2a4e3da  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
for pair in cost:cost56base cost:cost56b runs:runs56b latency:latency56b run:orphan56 wide:wide56 incident:incident56; do
  name=${pair%:*}
  out=${pair#*:}
  python3 -B "tests/fat_orphans/$name.py" "$d/$out" | cmp - <(sed '$d' "$d/$out.log")
  echo "$out PASS"
done
```

## 从完整克隆重新构建

```sh
set -eu
d=$(mktemp -d)
rev=e4e7ec59b19afcc267dd5ac9372bfd8b5ebd20d7
python3 tests/fat_orphans/cost.py "$d/base" --build 2dc6a57
for name in cost runs run wide incident; do
  python3 "tests/fat_orphans/$name.py" "$d/$name" --build "$rev"
done
taskset -c 4,6,8,10,12,14 python3 tests/fat_orphans/latency.py "$d/time" --build "$rev"
```

计时应独立运行。换机器时按实际可用 CPU 调整绑核集合，保留构建记录中的环境。
