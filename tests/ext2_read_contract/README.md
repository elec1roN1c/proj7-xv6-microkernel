# A · ext2 逻辑读的回复验证与换代

[接口 v1](../../docs/proj7-ext2-logical-read.md) · [12 月 16 日实测](../evidence/proj7-a-ext2-logical-1216/README.md)

在项目开发容器、仓库根目录跑。测试脚本取当前检出，生产源码由 `git archive` 从同一个包含 A、B 代码的候选导出。只含 A 发送端的分支缺少接收实现，不能单独部署。以下命令针对已发布的联调提交，需本地有该 Git 对象。

```sh
set -eu
unset CPPFLAGS
sha=3a03e5c4bbc69fefb30bf24ce5e83c5d2790ef9a
out=$(mktemp -d)
echo "$out"
for arch in riscv loongarch; do
  python3 tests/ext2_read_contract/run.py "$arch" "$sha" "$out/a-$arch"
done
```

三核 QEMU。测试镜像只加入一个前台程序和三个系统调用包装器，使用真实的内核发送端、文件服务和块服务。每个用例重新打开文件，另一个 fd 由 `dup` 得到。测试只对指定偏移和片长顺序注入一次故障。不能在同一次测试中并发运行其他 ext2 读者。

| 编号 | 受控变化 | 通过条件 |
| --- | --- | --- |
| 1–4 | 正确交付附件后，依次翻转回复中 inode、绝对偏移、片长、设备号的第 32 位（最低位为 0） | 返回 -1，哨兵字节不变，别名仍能从头读到 NEXTDATA。可识别只比较低 32 位的实现 |
| 5–6 | 将回复 op 改成 2 或 IPC_OP_ERROR | 同上，不能把等长的错误回复交付给用户 |
| 7 | 在 ipc_data 入口将长度减 1 | IPC 拒绝短附件，服务报错，偏移与缓冲区不变 |
| 8 | 文件服务收到首片后立即退出 | 新 PID 重发同一片，原 fd 读 NEXT，别名读 DATA |
| 9 | 12285 开始的 3+5 字节读取，第二片回错偏移 | 返回 -1，用户缓冲为 DIR?????，别名从 12285 重新读到 DIRind01next |
| 10 | 同样跨块，第二片暂存成功后、回复前退出 | 只重发第二片，原 fd 读 DIRind01，别名从 12293 读 next，随后 EOF |

对每次重发，内核探针比较原发送者及四项参数。主机检查 10 个注入点、2 次换代、12 个互异的内核 token、附件结果和应用返回。实际块定位、空洞、切入二级间接路径和 ELF 另见 B 的 `tests/ext2_user_map`，独立盘面判定由 C 负责。
