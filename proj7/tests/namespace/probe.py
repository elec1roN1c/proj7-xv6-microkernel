"""Compare mount admission and rollback in ordinary, fault and control boots."""
import argparse
import gzip
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from service.fat_snapshot import snapshot_fat
from stream_write.audit import FatImage, ext_file, fat_file, require

CONTROL = "e841c4da0854b19acc23e07c4ff2af32af2b1867"
ROOT = 2000 * 1024
FAT = 4096 * 1024


def damaged(volumes):
    # Work on a temporary mkfs image. Clear the ext2 root allocation and
    # turn the one-cluster FAT32 root into a self-loop in both FAT copies.
    require(len(volumes) == FAT + 65536 * 1024, "fixture length")
    v = bytearray(volumes)
    bitmap, = struct.unpack_from("<I", v, 2048 + 4)
    require(2 < bitmap < 4096 and v[bitmap * 1024] & 2, "root inode")
    v[bitmap * 1024] &= ~2
    require(struct.unpack_from("<HB", v, FAT + 14) == (32, 2) and
            struct.unpack_from("<II", v, FAT + 32) == (131072, 1024) and
            struct.unpack_from("<I", v, FAT + 44) == (2,), "FAT layout")
    for sector in (32, 1056):
        pos = FAT + sector * 512 + 8
        require(struct.unpack_from("<I", v, pos)[0] & 0xfffffff >= 0xffffff8, "root FAT")
        struct.pack_into("<I", v, pos, 2)
    return v


def run(arch, sha, out, control):
    out.mkdir(parents=True)
    (out / "revision").write_text(sha + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", sha, "src"]))
        shutil.copyfile(HERE / "mountprobe.c", src / "user/mountprobe.c")
        extra = [] if control else ["kernel/kernel-probe"]
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", HERE / "probe.mk",
                            "ARCH=" + arch, "UPROGS=user/_init user/_sh user/_mountprobe",
                            "kernel/kernel", "fs.img", *extra], cwd=src, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
        disk = Path(tmp) / "trial.img"

        def boot(mode, cpus, name):
            kernel = "kernel-probe" if mode == "fault" else "kernel"
            with Guest(arch, src / "kernel" / kernel, disk, out / name, cpus=cpus) as g:
                g.wait_for(b"\n$ ")
                log = g.shell("mountprobe " + mode)
                require(f"mountprobe {mode} PASS\n".encode() in log, out / name)

        shutil.copyfile(src / "fs.img", disk)
        with disk.open("r+b") as f:
            f.seek(ROOT)
            data = f.read()
            (out / "initial.gz").write_bytes(gzip.compress(data, compresslevel=1, mtime=0))
            f.seek(ROOT)
            f.write(damaged(data))
        boot("control" if control else "reject", 3, "damaged.log")
        with disk.open("rb") as f:
            f.seek(ROOT)
            (out / "stopped.gz").write_bytes(gzip.compress(f.read(), compresslevel=1, mtime=0))
        if control:
            return
        for cpus, mode in [(3, "live"), (1, "fault"), (3, "fault"), (8, "fault")]:
            tag = f"{mode}{cpus}"
            shutil.copyfile(src / "fs.img", disk)
            boot(mode, cpus, tag + ".log")
            boot("cold", cpus, tag + "-cold.log")
            with disk.open("rb") as f:
                f.seek(ROOT)
                (out / (tag + ".ext2")).write_bytes(f.read(FAT))
            snapshot_fat(disk, out / (tag + ".fat.gz"))


def audit(arch, out, control):
    def serial(name, cpus, mode):
        text = (out / name).read_text()
        cmd = text.splitlines()[0]
        require(cmd.startswith(f"qemu-system-{arch}64 ") and f" -smp {cpus} " in cmd and
                ("kernel-probe" in cmd) == (mode == "fault") and
                cmd.endswith("/trial.img,if=none,format=raw,id=x0,cache=directsync"), name)
        require(f"$ mountprobe {mode}\n" in text and text.count(f"mountprobe {mode} PASS\n") == 1
                and not re.search("FAIL|panic:|kerneltrap", text), name)
        if mode != "fault":
            require("proposal " not in text, name)
        return text

    initial = gzip.decompress((out / "initial.gz").read_bytes())
    require(damaged(initial) == gzip.decompress((out / "stopped.gz").read_bytes()),
            "mount attempt wrote the test volumes")
    mode = "control" if control else "reject"
    text = serial("damaged.log", 3, mode)
    rc = "0" if control else "-1"
    require(re.findall(rf"^mountprobe {mode} (\d+) result (-?\d+)$", text, re.M) ==
            [("2", rc), ("3", rc)], text)
    print(arch, mode, "2 root checks, both volumes byte-exact")
    if control:
        return

    table, = struct.unpack_from("<I", initial, 2048 + 8)
    stride, = struct.unpack_from("<H", initial, 1024 + 88)
    layout = {2: (2, table, stride or 128), 3: (2, 2080, 1)}
    for cpus, mode in [(3, "live"), (1, "fault"), (3, "fault"), (8, "fault")]:
        tag = f"{mode}{cpus}"
        text = serial(tag + ".log", cpus, mode)
        cold = serial(tag + "-cold.log", cpus, "cold")
        require(text.split(" -drive file=")[1].splitlines()[0] ==
                cold.split(" -drive file=")[1].splitlines()[0], "changed disk")
        proposals = []
        for label, raw in [(mode, text), ("cold", cold)]:
            rows = re.findall(rf"^mountprobe {label} (\d+) pid (\d+) (\d+)$", raw, re.M)
            require([d for d, _, _ in rows] == ["2", "3"] and rows[0][-1] == rows[1][1], rows)
            for dev, old, new in rows:
                dev, old, new = map(int, (dev, old, new))
                if label == "fault":
                    require(new > old > 0, rows)
                    for i in range(7):
                        proposals.append((dev, i, old if i < 6 else new, *layout[dev]))
                else:
                    require(old == new > 0, rows)
        recorded = re.findall(r"^proposal (\d+) (\d+) pid (\d+) root (\d+) start (\d+) stride (\d+)$",
                              text, re.M)
        require([tuple(map(int, row)) for row in recorded] == proposals, (tag, recorded))
        require(ext_file(out / (tag + ".ext2"), "file")[1] == b"ext2", tag)
        require(fat_file(FatImage(out / (tag + ".fat.gz")), "file")[1] == b"fat32", tag)
        print(arch, tag, len(proposals), "plans, busy and cold reads, stopped partitions PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", metavar="REV")
    args = parser.parse_args()
    rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                  args.build + "^{commit}"], text=True).strip() if args.build else None
    pins = set()
    for arch in ("riscv", "loongarch"):
        for control in (True, False):
            d = args.out.resolve() / arch / ("before" if control else "after")
            if rev:
                run(arch, CONTROL if control else rev, d, control)
            sha = (d / "revision").read_text().strip()
            if control:
                require(sha == CONTROL, d)
            else:
                require(re.fullmatch("[a-f0-9]{40}", sha) and sha != CONTROL, d)
                pins.add(sha)
            audit(arch, d, control)
    require(len(pins) == 1, pins)
