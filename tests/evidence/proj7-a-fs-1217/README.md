# A 独立验证文件服务迁移

## 读取

回退基准 `dc4a927`。在测试镜像中让 ext2 旧映射入口返回失败，基准双端均在 274432 处无法读取 LASTmore。切到 `674c94f` 后两端通过，见 [ext2 对照](ext2.tar.gz)。在 FAT32 迁移之前，拒绝原映射入口后，`28924cd` 两端的 /fat/go 装载均在偏移 0 处失败，见 [读取验收包](reads.tar.gz) 的 fatdeny。拒绝逻辑只链接到测试镜像，写入保留单独授权。

双端集成用 `fa26b4b` 的生产源码和检查器，补充主机和反例测试用 `7850941`。每端均跑普通和带探针的镜像。FAT32 冷读、跨簇和 ELF 的首簇、表和数据块根据停机分区重算。偏移 509 起的 522 字节由 3、512、7 字节组成，后两片由文件服务发起 FAT 或数据块读。dup 共享偏移后余 9 字节，EOF 无额外请求。验收包省略编译日志和运行整盘，含串口、路由表和独立分区。解包后在解包目录执行 `sha256sum -c final2.sha256`。

在开发容器检出 `7850941`，于仓库根目录执行以下命令。建议留 20 GiB 空间。

```sh
set -eu
unset CPPFLAGS
out=$(mktemp -d)
cc -Wall -Werror -fno-builtin -Isrc -fsanitize=undefined,bounds tests/ext2_user_map/service.c -o "$out/service"
"$out/service"
for a in riscv loongarch; do
  python3 tests/integration/run.py "$a" fa26b4b "$out/$a" --ack --two-writers
  python3 tests/service/test_fat32_read_route.py "$out/$a/files"
done
```

范围限普通文件和 ELF 的服务读路径。内核仍负责打开文件、获取 inode、文件长度、锁、缓存和截断，启动阶段与目录路径另计。ext2 支持当前 1 KiB 单组镜像到二级间接块。FAT32 使用 512 字节扇区，簇链暂按每次请求从头遍历，单次遍历复用同一块的 FAT 表项。极长或高度碎片化文件可能出现二次增长，尚未测量大文件性能。检测越界、提前结束、自环和回到起始簇，未覆盖任意多节点环。读取块 0 仅放行已注册文件服务对 FAT32 引导记录的请求。
