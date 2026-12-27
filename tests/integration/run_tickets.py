"""Exercise application tickets using ordinary kernel/kernel and the public user ABI."""
import argparse
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from run_two_writers import HERE, INITIAL, Guest, copy_disk, require, send
from run_slots import records, superblock

BEFORE = "e5afa351acf58fb78ecb63f2f673886a4b832403"
WIDE = "-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_PAIR_ACK -DPROJ7_FOLD_ACK"


def build(arch, sha, out, work, sector):
    """Use only the revision's production sources. Add guests to the disk, not the kernel."""
    src = work / "src"
    with tempfile.TemporaryFile() as tar:
        subprocess.run(["git", "archive", sha, "src"], cwd=HERE.parents[1], stdout=tar, check=True)
        tar.seek(0)
        subprocess.run(["tar", "-xf", "-", "-C", work], stdin=tar, check=True)
    for name in ("left", "right", "fresh"):
        (src / name).write_bytes(INITIAL + b"\n")
    programs = "user/_init user/_sh user/_cat user/_receipt_id left right fresh"
    shutil.copyfile(HERE / "receipt_id.c", src / "user/receipt_id.c")
    flags = WIDE + (" -DPROJ7_SECTOR_ACK" if sector else "")
    with (out / "build.log").open("wb") as log:
        subprocess.run(["make", "-j4", "ARCH=" + arch, "CPPFLAGS=" + flags, "UPROGS=" + programs,
                        "kernel/kernel", "fs.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    kernel = src / "kernel/kernel"
    (out / "revision").write_text(f"{arch} {sha} {flags}\n{hashlib.sha256(kernel.read_bytes()).hexdigest()}\n")
    return kernel, src / "fs.img"


def check_ids(case, before):
    blocks = [(case / (name + ".bin")).read_bytes() for name in ("held", "hidden", "new")]
    for sb, key in zip(blocks, (2, 2, 3)):
        require(sb[128:136] == (bytes(8) if before else struct.pack("<II", key, key ^ 0xffffffff)), case)
    old, hidden, new = [records(sb)[0] for sb in blocks]
    require(old[1:3] == (2, (2 << 32)+1) and old[4:] == (0, 4, 4), old)
    require(hidden[1:3] == (2, (1 << 32)+2) and hidden[4:] == (1, 1, 1), hidden)
    require(new[:2] == old[:2] and new[3:] == old[3:] and new[2] == ((2 if before else 3) << 32)+1, new)
    print("across boots", old[2], hidden[2], new[2], "collision reproduced" if before else "fresh ID PASS")


def id_cycle(arch, kernel, seed, out, before):
    case = out / "id"
    case.mkdir()
    disk = case / "disk.img"
    copy_disk(seed, disk)
    with Guest(arch, kernel, disk, case / "old.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        send(g, "receipt_id old")
        g.wait_for(b"id saved\n")
        (case / "held.bin").write_bytes(superblock(disk))
        send(g, "")
        g.wait_for(b"id done\n$ ")
    (case / "hidden.bin").write_bytes(superblock(disk))
    with Guest(arch, kernel, disk, case / "new.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        require(g.shell("receipt_id new").endswith(b"id done\n$ "), case)
        require(g.shell("cat left right").endswith(b"ab23456789XY\nCCCC456789XY\n$ "), case)
    (case / "new.bin").write_bytes(superblock(disk))
    check_ids(case, before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--sector-ack", action="store_true")
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True, cwd=HERE).strip()
    arch, out = args.arch, args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        kernel, seed = build(arch, sha, out, Path(tmp), args.sector_ack)
        id_cycle(arch, kernel, seed, out, sha == BEFORE)


if __name__ == "__main__":
    main()
