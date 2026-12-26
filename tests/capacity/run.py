"""Fill the real maps and cross allocation thresholds on four clean boots."""
import argparse
import io
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from service.audit_root_write import require
from service.fat_snapshot import snapshot_fat
from stream_write.run import mount


def populate(image, first=5):
    # Reserve a contiguous extent with a valid file. Both FAT copies agree.
    base = (2000+4096)*1024
    with image.open("r+b") as f:
        f.seek(base)
        boot = f.read(512)
        require(struct.unpack_from("<HBHB", boot, 11) == (512, 1, 32, 2) and
                struct.unpack_from("<II", boot, 32) == (131072, 1024), "mkfat32 layout")
        clusters = 131072 - 32 - 2048
        fat = b"".join(struct.pack("<I", c+1 if c < clusters-1 else 0x0fffffff)
                       for c in range(first, clusters))
        for sec in (32, 1056):
            f.seek(base + sec*512 + first*4)
            f.write(fat)
        for sec in (1, 7):
            f.seek(base + sec*512 + 488)
            f.write(b"\xff"*8)  # the on-disk free-space hints are optional
        record = bytearray(32)
        record[:12] = b"FILLER  BIN\x20"
        struct.pack_into("<HI", record, 26, first, (clusters-first)*512)
        f.seek(base + 2080*512 + 160)
        require(f.read(32) == bytes(32), "fixture already occupied")
        f.seek(-32, 1)
        f.write(record)
        if first > 5:
            f.seek(base + 65536 * 1024 - 512)
            f.write(b"\x5a"*512)


def command(g, dev, action, index=0):
    result = g.shell(f"capacity {dev} {action} {index}")
    require(f"capacity {dev} {action} PASS\n".encode() in result, f"{g.serial}: {result!r}")
    return result


def exercise(arch, src, out, inodes):
    image = src / "fs.img"
    if inodes:
        phases = ("fillids", "rejectids", "reuseids", "coldids")
    else:
        populate(image)
        phases = ("prepare", "reject", "resume", "cold")
    for phase in phases:
        with Guest(arch, src/"kernel/kernel", image, out/f"{phase}.log", cpus=3) as g:
            mount(g, phase == phases[0])
            for dev in ((1, 2) if inodes else (1, 2, 3)):
                if phase == "fillids":
                    for i in range(17):
                        if b"ids filled " in command(g, dev, phase, i):
                            break
                    else:
                        raise ValueError("inode map not full")
                else:
                    command(g, dev, phase)
                if phase == "prepare" and dev == 2:
                    for group in range(6):
                        command(g, dev, "pack", group)
                if phase == "prepare" and dev != 3:
                    for i in range(24):
                        if b"capacity allocated 0\n" in command(g, dev, "fill", i):
                            break
                    else:
                        raise ValueError("volume not full")
                print(arch, phase, dev, "PASS", flush=True)
        with image.open("rb") as f:
            (out/f"{phase}.xv6").write_bytes(f.read(2000*1024))
            (out/f"{phase}.ext2").write_bytes(f.read(4096*1024))
        if not inodes:
            snapshot_fat(image, out/f"{phase}.fat.gz")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=("riscv", "loongarch"))
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--inodes", action="store_true", help="fill real xv6 and ext2 inode maps")
    mode.add_argument("--directories", action="store_true", help="cross directory allocation boundaries")
    mode.add_argument("--proposals", action="store_true", help="vary directory growth plans with space available")
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    (out/"revision.txt").write_text(f"{sha} {args.arch}\n")
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(subprocess.check_output(["git", "archive", sha, "src"]))) as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp)/"src"
        shutil.copyfile(HERE/"guest.c", src/"user/capacity.c")
        with (out/"build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE/"test.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "fs.img"], cwd=src,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        if args.proposals:
            from capacity.proposals import exercise_proposals
            exercise_proposals(args.arch, src, out)
        elif args.directories:
            from capacity.directories import exercise_dirs
            exercise_dirs(args.arch, src, out)
        else:
            exercise(args.arch, src, out, args.inodes)


if __name__ == "__main__":
    main()
