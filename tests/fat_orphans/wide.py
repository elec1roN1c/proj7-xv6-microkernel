"""Exercise FAT recovery with 257 sibling directories and a live file in the last one."""

import argparse
from pathlib import Path
import re
from struct import pack_into
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal.run import Guest
from service.fat_snapshot import FatImage, snapshot_fat
from stream_write.audit import require

CONTROL = "8bf60698f750ff78c9340c3594230bdf20d6f3cc"
OFFSET = (2000 + 4096) * 1024
LEDGER = 15 * 1024
MODES = ("clean", "orphan", "conflict")


def fixture(seed, mode):
    # Keep mkfat32's five root entries and two long-name fixture files.
    # The extended root occupies cluster 2 and 5..20, D000..D256 occupy
    # 21..277. Cluster 278 belongs to D256/LATE, 279 has no live name.
    data = bytearray(seed.data)
    require(data[3:11] == b"P7XV6O01" and (seed.fat, seed.start) == (32*512, 2080*512)
            and not any(data[LEDGER:LEDGER+1024]) and not any(data[seed.start+3*512:]),
            "unexpected mkfat32 seed")

    def link(c, to=0x0fffffff):
        for table in (seed.fat, (seed.fat + seed.start)//2):
            pack_into("<I", data, table + 4*c, to)

    def entry(parent, slot, name, first, size=0):
        pos = seed.start + (parent-2)*512 + slot*32
        pack_into("<11sB14xHI", data, pos, name.encode().ljust(11), 32 if size else 16, first, size)

    root = [2, *range(5, 21)]
    for c, nxt in zip(root, root[1:]):
        link(c, nxt)
    link(root[-1])
    for i in range(257):
        c = 21 + i
        link(c)
        block, slot = divmod(i + 5, 16)
        entry(root[block], slot, f"D{i:03}", c)
        entry(c, 0, ".", c)
        entry(c, 1, "..", 2)
    link(278)
    entry(277, 2, "LATE", 278, 9)
    pos = seed.start + (278-2)*512
    data[pos:pos+9] = b"survived\n"
    if mode != "clean":
        link(279)
        for base in (LEDGER, LEDGER+220):
            pack_into("<II", data, base, 279, 278 if mode == "conflict" else 0)
    return data


def run(arch, out, rev):
    out.mkdir(parents=True)
    (out / "revision").write_text(rev + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", rev, "src"]))
        src = Path(tmp) / "src"
        with (out / "build.log").open("wb") as f:
            subprocess.run(["make", "-j4", "ARCH=" + arch,
                            "UPROGS=user/_init user/_sh user/_mkdir user/_mount user/_cat",
                            "kernel/kernel", "fs.img"], cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)
        disk = src / "fs.img"
        snapshot_fat(disk, out / "seed.gz")
        seed = FatImage(out / "seed.gz")
        original = disk.read_bytes()[:OFFSET]
        for mode in MODES:
            with disk.open("wb") as f:
                f.write(original)
                f.write(fixture(seed, mode))
            snapshot_fat(disk, out / (mode + "-input.gz"))
            with Guest(arch, src / "kernel/kernel", disk, out / (mode + ".log"), cpus=3) as g:
                g.wait_for(b"\n$ ")
                g.shell("mkdir /fat")
                if b"mount: fat32 on /fat dev 3" in g.shell("mount fat32 /fat"):
                    g.shell("cat /fat/d256/late")
            snapshot_fat(disk, out / (mode + ".gz"))


def audit(arch, out, control):
    seed = FatImage(out / "seed.gz")
    for mode in MODES:
        raw = (out / (mode + ".log")).read_text()
        accepted = mode == "clean" or (mode == "orphan" and not control)
        result = ("fat32 on /fat dev 3\n$ cat /fat/d256/late\nsurvived" if accepted else "failed")
        require(raw.startswith(f"qemu-system-{arch}64 ") and " -smp 3 " in raw
                and "cache=directsync" in raw and "init: required svcfs ready" in raw
                and not re.search("panic:|kerneltrap|FAIL", raw)
                and raw.endswith(f"$ mkdir /fat\n$ mount fat32 /fat\nmount: {result}\n$ "), out / mode)
        initial = fixture(seed, mode)
        require(FatImage(out / (mode + "-input.gz")).data == initial, mode + " fixture")
        # The valid recovery may only clear 279 in both FATs and the ledger.
        expected = fixture(seed, "clean") if accepted else initial
        require(FatImage(out / (mode + ".gz")).data == expected, mode + " partition")
        print(arch, out.name, mode, "mounted, late child intact" if accepted else "refused, unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--build")
    args = parser.parse_args()
    pins = set()
    for arch in ("riscv", "loongarch"):
        for label, ref in (("before", CONTROL), ("after", args.build)):
            out = args.folder / arch / label
            if args.build:
                sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                               ref + "^{commit}"], text=True).strip()
                run(arch, out, sha)
            rev = (out / "revision").read_text().strip()
            require(re.fullmatch("[0-9a-f]{40}", rev) and (rev == CONTROL) == (label == "before"), out)
            if label == "after":
                pins.add(rev)
            audit(arch, out, label == "before")
    require(len(pins) == 1, "different candidates")
