"""Recover the RC1 AI disclosure ZIP from the checked-out team handoff, offline."""
import hashlib
from pathlib import Path
import tempfile
import zipfile

home = Path(__file__).resolve().parent
project = home / 'proj7'
output = home / 'proj7-Dedsec-RC1-AI.zip'
expected = '8ae6e676affd5ff76cc27f77303c1c9d034e8c3262d463578d098d712adcf39b'
manifest = '9954cc324548d93e0542d47a8fec4ff77e2702be241cf441cb3c693f8f50183f'
scripts = {'tests/block_svc/run.sh', 'tests/release/inspect.sh'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


if output.exists():
    if sha(output.read_bytes()) != expected:
        raise SystemExit('已存在同名文件且摘要不同，未写入。请在干净的交接目录复核。')
    print('已有相同的 RC1 AI 说明版工程包，校验通过。')
    raise SystemExit
sums = (project / 'SHA256SUMS').read_bytes()
if sha(sums) != manifest:
    raise SystemExit('清单已变更。请在补材料之前用干净的交接目录恢复。')
with tempfile.TemporaryDirectory(dir=home) as folder:
    tmp = Path(folder) / output.name
    with zipfile.ZipFile(tmp, 'x') as archive:
        for line in sums.decode().splitlines() + [manifest + '  SHA256SUMS']:
            digest, name = line.split('  ', 1)
            data = (project / name).read_bytes()
            if sha(data) != digest:
                raise SystemExit(f'原文件校验失败 {name}，请在干净的交接目录恢复。')
            info = zipfile.ZipInfo('proj7/' + name, (2026, 12, 27, 6, 42, 22))
            info.create_system = 3
            info.external_attr = (0o100755 if name in scripts else 0o100644) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    if sha(tmp.read_bytes()) != expected:
        raise SystemExit('当前环境生成的压缩字节有差异。请在 Ubuntu 24.04 的 Python 3.12 下运行。')
    if output.exists():
        raise SystemExit('同名文件已出现，未写入。')
    tmp.rename(output)
print(output.name, expected, 'PASS')
