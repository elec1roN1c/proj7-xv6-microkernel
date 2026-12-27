# 12 月 25 日双架构集成验收

被测提交 `7e21bcc350e0f1fb7ae768e053a85c11ac1464ab`，生产源码树 `f27650e373b4ca916dd0cbed389e5ad62017b841`。RISC-V 与 LoongArch 的完整集成均通过。归档保留两架构的串口、构建日志、路由表和校验信息，并保留满盘、命名空间、连续接替的磁盘快照。其他大体积磁盘镜像未打包，可按下方命令重建。

| 项目 | 每架构观察 |
|---|---|
| 文件流与故障 | 216 次请求、19 个文件、6 次服务退出、11 个拒绝用例；ext2 双重间接映射另有 275 次请求 |
| 创建与命名空间 | 6 个新身份核对、9 个无效创建拒绝、3 个已有文件重开；混合客户端结果逐字节核对 |
| 三卷满盘 | 准备时空闲 1、1、0；拒绝后分区不变；释放空间续写后均为 0；冷启动一致 |
| 连续接替 | 块服务及三代文件服务接替，原业务请求只写一次，查询和确认分别重复，普通内核复读 |

归档 SHA-256 为 `9f356edf07bdcade1cf2f844c1c658087030016311731c7a7b4948f166f3463a`。

旧版审计提示里的 `no free ID` 只对应前一步的注入。已有文件重开使用服务实际返回的标记，不能凭此推断 inode 已耗尽。

## 离线核对

```sh
set -eu
p=tests/evidence/proj7-gate-1225/dual.tar.xz
echo "9f356edf07bdcade1cf2f844c1c658087030016311731c7a7b4948f166f3463a  $p" | sha256sum -c -
d=$(mktemp -d)
python3 -m tarfile --filter data -e "$p" "$d"
(cd "$d" && sha256sum --quiet -c SHA256SUMS)
# 本包冻结于新增截断用例前，使用当时的审计脚本。
git archive 7e21bcc tests ':!tests/evidence' | tar -xf - -C "$d"
for a in riscv loongarch; do
  python3 tests/capacity/audit.py "$d/$a/capacity"
  python3 "$d/tests/namespace/audit.py" "$d/$a/namespace"
  python3 tests/file_block_handoff/audit_cascade.py "$d/$a/cascade"
  python3 tests/file_block_handoff/test_cascade.py "$d/$a/cascade"
done
```

## 从固定提交重跑

需要包含该提交的完整 Git 历史及 README 中的开发容器。

```sh
set -eu
d=$(mktemp -d)
git clone --quiet --local --no-checkout . "$d/checkout"
git -C "$d/checkout" checkout --quiet --detach 7e21bcc
for a in riscv loongarch; do
  python3 "$d/checkout/tests/integration/run.py" "$a" 7e21bcc "$d/$a" --ack --two-writers
done
```

测试专用内核负责确定故障时点。普通内核用于正常路径及冷启动复核。满盘拒绝和服务进程退出不能证明任意断电或介质故障下的原子性。
