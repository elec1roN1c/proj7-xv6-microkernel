"""Check an ordinary cold and warm cat against both registered services."""
import argparse
import io
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

PAYLOAD = b"proj7 read path: cold and warm reads return these same bytes.\n"
BSIZE = 1024


def check(output, image, cold, pids):
    lines = output.decode().splitlines()
    start, = [i for i, line in enumerate(lines) if line.startswith("readpath: begin")]
    end, = [i for i, line in enumerate(lines) if line.startswith("readpath: end")]
    begin = re.fullmatch(r"readpath: begin app=(\d+) fs=(\d+) ino=(\d+) off=0 len=(\d+)", lines[start])
    if not begin or start >= end:
        raise ValueError("invalid file request or order")
    app, fs, ino, length = map(int, begin.groups())
    if fs != pids[0] or app in pids or length != len(PAYLOAD) or lines[end] != f"readpath: end app={app} sender={fs}":
        raise ValueError("invalid file read identity, size or reply")
    if lines[end + 1:] != [PAYLOAD.decode().rstrip("\n"), "$ "]:
        raise ValueError("cat did not emit the expected bytes after the reply")

    # Locate this inode's direct data block on the pristine root image.
    with image.open("rb") as disk:
        disk.seek(BSIZE)
        magic, _, _, ninodes, _, _, inodestart, _ = struct.unpack("<8I", disk.read(32))
        if magic != 0x10203040 or not 0 < ino < ninodes:
            raise ValueError("invalid xv6 superblock or fixture inode")
        disk.seek(inodestart * BSIZE + ino * 64)
        typ, _, _, _, size, block = struct.unpack("<4H2I", disk.read(16))
        disk.seek(block * BSIZE)
        if typ != 2 or size != length or disk.read(length) != PAYLOAD:
            raise ValueError("on-disk inode does not identify the expected file")
    target = f"readpath: block fs={fs} sender={pids[1]} dev=1 block={block} count=1 len=1024"
    if lines.count(target) != int(cold) or lines[start + 1:end].count(target) != int(cold):
        raise ValueError("unexpected number or position of data-block completions")
    return ino, block


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="readpath-") as tmp:
        src = Path(tmp) / "src"
        archive = subprocess.check_output(["git", "archive", "HEAD", "src"], cwd=HERE.parents[1])
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            tree.extractall(tmp, filter="data")
        (src / "chainproof").write_bytes(PAYLOAD)
        with (args.out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "readpath.mk"),
                            f"ARCH={args.arch}", "kernel/kernel-readpath", "fs.img"], cwd=src,
                           check=True, stdout=log, stderr=subprocess.STDOUT)
        image = src / "fs.img"
        disk = Path(tmp) / "test.img"
        shutil.copyfile(image, disk)
        with Guest(args.arch, src / "kernel/kernel-readpath", disk, args.out / "serial.txt", cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            for role in ("svcfs", "svcblock"):
                if f"init: required {role} ready".encode() not in guest.output:
                    raise ValueError(f"{role} missing at startup")
            cold = guest.shell("cat chainproof")
            # PID of the reply sender is supplied by IPC. The wrapper also checked the registry.
            fs, = set(map(int, re.findall(rb"readpath: begin app=\d+ fs=(\d+)", cold)))
            blk, = set(map(int, re.findall(rb"readpath: block fs=\d+ sender=(\d+)", cold)))
            if min(fs, blk) <= 0 or fs == blk:
                raise ValueError("registered FS and block service must be distinct")
            pair = (fs, blk)
            key = check(cold, image, True, pair)
            if check(guest.shell("cat chainproof"), image, False, pair) != key:
                raise ValueError("warm read changed inode or data block")
            print(f"{args.arch} PASS fs={fs} block_service={blk} inode={key[0]} data_block={key[1]}")


if __name__ == "__main__":
    main()
