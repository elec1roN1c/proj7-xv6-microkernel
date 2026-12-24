#!/usr/bin/env bash
# Run after a clean build. Embedded files must match the actual ELF bytes.
set -eu
cd "$(dirname "$0")/../../src"
case "$1" in
  riscv)     tool=riscv64-unknown-elf ;;
  loongarch) tool=loongarch64-linux-gnu ;;
  *) exit 2 ;;
esac
test -f ".arch-$1"
echo 'beaeee570a619209c127f4e5d022f29e7dabed8f2f14d4cda20186abff0daaf1  user/usertests.c' | sha256sum -c -
"$tool-size" kernel/kernel user/_svc*.elf
python3 - "$tool-nm" <<'PY'
import hashlib
from pathlib import Path
import subprocess
import sys

kernel = Path("kernel/kernel").read_bytes()
symbols = {}
for line in subprocess.check_output([sys.argv[1], "--defined-only", "kernel/kernel"], text=True).splitlines():
    address, kind, name = line.split(maxsplit=2)
    if name in {"vfs_readi", "ext2_readi", "fat32_readi", "vfs_writei", "ext2_writei", "fat32_writei"}:
        raise SystemExit(f"legacy VFS data callback: {name}")
    if name.startswith("virtio_disk_"):
        raise SystemExit(f"kernel still links legacy block driver: {name}")
    symbols[name] = int(address, 16)
for role in ("svcsuper", "svcblock", "svcconsole", "svcfs"):
    payload = Path(f"user/_{role}.elf").read_bytes()
    length = symbols[role+"_end"] - symbols[role+"_start"]
    if len(payload) != length or kernel.count(payload) != 1 or not payload.startswith(b"\x7fELF"):
        raise SystemExit(f"bad embedded image: {role}")
    print(role, length, hashlib.sha256(payload).hexdigest())
print("PASS: embedded services verified, legacy disk and VFS data symbols absent")
PY
