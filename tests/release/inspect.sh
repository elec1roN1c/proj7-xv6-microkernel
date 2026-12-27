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
python3 - "$tool-nm" "$1" <<'PY'
import hashlib
from pathlib import Path
import struct
import subprocess
import sys


def load_segments(image, name):
    # ELF64 little-endian. Permit an address only inside a file-backed LOAD.
    machine = {"riscv": 243, "loongarch": 258}[sys.argv[2]]
    if (len(image) < 64 or image[:7] != b"\x7fELF\x02\x01\x01" or
            struct.unpack_from("<HHI", image, 16) != (2, machine, 1)):
        raise SystemExit(f"wrong executable format or architecture: {name}")
    entry, start = struct.unpack_from("<QQ", image, 24)
    size, count = struct.unpack_from("<HH", image, 54)
    if size != 56 or start + count * size > len(image):
        raise SystemExit(f"invalid program headers: {name}")
    segments = []
    for i in range(count):
        kind, flags, off, va, _, filesz, memsz, _ = struct.unpack_from("<II6Q", image, start + i * size)
        if kind == 1:
            if filesz > memsz or off + filesz > len(image):
                raise SystemExit(f"invalid LOAD: {name}")
            segments.append((va, va + filesz, off, flags))
    if not any(lo <= entry < hi and flags & 1 for lo, hi, _, flags in segments):
        raise SystemExit(f"entry outside executable bytes: {name}")
    return segments


kernel = Path("kernel/kernel").read_bytes()
loads = load_segments(kernel, "kernel")
symbols = {}
for line in subprocess.check_output([sys.argv[1], "--defined-only", "kernel/kernel"], text=True).splitlines():
    address, kind, name = line.split(maxsplit=2)
    if name in {"vfs_readi", "ext2_readi", "fat32_readi", "vfs_writei", "ext2_writei", "fat32_writei"}:
        raise SystemExit(f"legacy VFS data callback: {name}")
    if name.split(".")[0] in {"vfs_lookup", "dirlookup", "xv6_lookup", "ext2_lookup",
                              "fat32_lookup", "fat32_find_entry", "fat32_lookup_lfn"}:
        raise SystemExit(f"legacy directory name scan: {name}")
    if name.startswith("__wrap_"):
        raise SystemExit(f"test wrapper linked: {name}")
    if name.startswith("virtio_disk_"):
        raise SystemExit(f"kernel still links legacy block driver: {name}")
    symbols[name] = int(address, 16)
for role in ("svcprobe", "svcsuper", "svcblock", "svcconsole", "svcfs"):
    payload = Path(f"user/_{role}.elf").read_bytes()
    load_segments(payload, role)
    start, end = symbols[role+"_start"], symbols[role+"_end"]
    offsets = [off + start - lo for lo, hi, off, flags in loads
               if flags & 4 and lo <= start < end <= hi]
    if len(offsets) != 1 or end - start != len(payload):
        raise SystemExit(f"bad embedded range: {role}")
    pos = offsets[0]
    if kernel[pos:pos + len(payload)] != payload or kernel.count(payload) != 1:
        raise SystemExit(f"bad embedded image: {role}")
    print(role, len(payload), hex(pos), hashlib.sha256(payload).hexdigest())
print("PASS: five embedded images match LOAD bytes and architecture, no test wrappers or legacy I/O")
PY
