"""Recover a copy of the recorded 32817/1 interruption, never a general FAT volume."""
import argparse
from hashlib import sha256
from pathlib import Path
from struct import pack_into, unpack_from
import subprocess
import tempfile

from audit import Model, NAMES, RESULT, STEP, plan, replay, require, root_file, fat_file
from layout import fat_allocation, root_allocation
from journal.run import Guest
from service.fat_snapshot import FatImage, snapshot_fat
from stream_write.run import mount

# Only this stopped test image has both a known operation tape and a flat directory.
ORIGINAL = "03b9ca724204c502462e5050c9ddaec2a4d965331af5718de8419663fb3388cc"


def recover(src):
    root = (src / "root.img").read_bytes()
    root_allocation(root)
    tape = plan(32817)
    require(root_file(root, "steps")[1] == tape, "action tape")
    for dev in (1, 2):
        replay(dev, tape, root_file(root, "live" + str(dev))[1])
    driver = (src / "model50.log").read_text()
    live = (src / "live.log").read_text()
    require("timed out waiting" in driver and driver.endswith("/32817-1/live.log\nEXIT:1\n") and
            "replace 3 768 4 " in live and "fsmodel live 3 bytes=" not in live, "interruption")
    fat = FatImage(src / "fat.gz")
    require(sha256(fat.data).hexdigest() == ORIGINAL, "not the recorded volume")
    mirror = (fat.fat + fat.start) // 2
    require(fat.data[fat.fat:mirror] == fat.data[mirror:fat.start], "FAT mirrors")

    model = Model(3)
    for i, (op, a, b, n) in enumerate(STEP.iter_unpack(tape)):
        model.apply(i, op.decode(), a, b, n)
        if i == 951:
            require(op == b"w" and a == 4 and n == 1031, "interrupted write")
            break
    expected = bytearray()
    for number in range(NAMES):
        data = model.files.get(number)
        if data is None:
            expected += RESULT.pack(-1)
        else:
            require(fat_file(fat, f"q{number}")[1] == data, "named file")
            expected += RESULT.pack(len(data)) + data

    # The two descriptions still referred to removed names. The second
    # write had reached the end of its 25th cluster, not its 26th.
    repaired = bytearray(fat.data)
    cleared = set()
    for fd, first, size, clusters in ((3, 24, 6713, 14), (4, 28, 12984, 25)):
        file = model.fd[fd].data
        require(len(file) == size and all(file is not v for v in model.files.values()), "open unlink")
        clus = first
        raw = bytearray()
        for _ in range(clusters):
            require(2 <= clus < 2 + (len(repaired) - fat.start) // 512 and
                    clus not in cleared, "cluster chain")
            cleared.add(clus)
            off = fat.start + 512 * (clus - 2)
            raw += fat.data[off:off+512]
            for start in (fat.fat, mirror):
                pack_into("<I", repaired, start + 4 * clus, 0)
            clus, = unpack_from("<I", fat.data, fat.fat + 4 * clus)
        require(clus >= 0x0ffffff8 and raw == file[:len(raw)].ljust(len(raw), b"\0"), "orphan data")
    print("Two removed files match 6713 bytes and 12800 of 12984 bytes. Freed", len(cleared),
          "clusters only in the reconstructed copy.")
    return fat.data, repaired, expected


def boot(src, dst, before, after, cut):
    dst.mkdir(parents=True)
    rev = (src / "revision").read_text().strip()
    with tempfile.TemporaryDirectory() as temp:
        kernel = Path(temp) / "src/kernel/kernel"
        subprocess.run(["tar", "-xf", "-", "-C", temp], check=True,
                       input=subprocess.check_output(["git", "archive", rev, "src"]))
        with (dst / "build.log").open("wb") as f:
            subprocess.run(["make", "-j4", "ARCH=loongarch", "kernel/kernel"],
                           cwd=kernel.parents[1], stdout=f, stderr=subprocess.STDOUT, check=True)
        disk = Path(temp) / "reboot.img"
        prefix = (src / "root.img").read_bytes() + (src / "ext2.img").read_bytes()
        for name, volume in (("original", before), ("copy", after)):
            case = dst / name
            case.mkdir()
            disk.write_bytes(prefix + volume)
            with Guest("loongarch", kernel, disk, case / "cold.log", cpus=1) as g:
                mount(g, False)
                g.shell("fsmodel cold 3")
            with disk.open("rb") as f:
                (case / "root.img").write_bytes(f.read(2000 * 1024))
                require(f.read(4096 * 1024) == prefix[2000 * 1024:], "ext2 changed")
            snapshot_fat(disk, case / "fat.gz")
        root = (cut / "root.img").read_bytes()
        extra = (cut / "ext2.img").read_bytes() + FatImage(cut / "fat.gz").data
        disk.write_bytes(root + extra)
        with Guest("loongarch", kernel, disk, dst / "root.log", cpus=1) as g:
            g.wait_for(b"\n$ ")
        data = disk.read_bytes()
        require(data[len(root):] == extra, "other volumes changed")
        (dst / "reclaimed.img").write_bytes(data[:len(root)])


def check_root(cut, dst):
    # A separate timed run of the same workload stopped on the xv6 root.
    before = (cut / "root.img").read_bytes()
    after = (dst / "reclaimed.img").read_bytes()
    require(root_file(before, "steps")[1] == plan(32817), "wrong root test")
    table = unpack_from("<I", before, 1024 + 24)[0] * 1024
    log = (dst / "root.log").read_text()
    require("init: required svcfs ready" in log and "\n$ " in log and
            not any(x in log for x in ("panic:", "FAIL", "kerneltrap")), "root stop")
    for ino, size in ((19, 4234), (24, 3755)):
        off = table + ino * 64
        require(unpack_from("<H4xHI", before, off) == (2, 0, size) and
                unpack_from("<H", after, off) == (0,) and
                f"ireclaim: orphaned inode {ino}\n" in log, "orphan not reclaimed")
    root_allocation(after)
    for name in ("q0", "q1", "q2", "q5"):
        require(root_file(before, name) == root_file(after, name), "changed live file")
    print("xv6 cold boot reclaimed two inodes with zero links. Four visible names unchanged.")


def audit(dst, before, after, expected):
    for name, volume in (("original", before), ("copy", after)):
        case = dst / name
        log = (case / "cold.log").read_text()
        require(" -smp 1 " in log and "init: required svcfs ready" in log and
                f"$ fsmodel cold 3\nfsmodel cold 3 bytes={len(expected)}\n$ " in log and
                not any(s in log for s in ("panic:", "FAIL", "kerneltrap")), "cold command")
        root = (case / "root.img").read_bytes()
        root_allocation(root)
        require(root_file(root, "cold3")[1] == expected, "visible files")
        fat = FatImage(case / "fat.gz")
        require(fat.data == volume, "FAT changed during cold read")
        if name == "original":
            try:
                fat_allocation(fat)
            except ValueError as error:
                require(str(error) == "FAT32 lost cluster", str(error))
            else:
                raise ValueError("missing negative control")
        else:
            fat_allocation(fat)
        print(name, "cold bytes verified:", len(expected))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--boot", action="store_true")
    args = ap.parse_args()
    incident = args.src / "fat"
    cut = args.src / "xv6/1/loongarch/32817-1"
    require((incident / "revision").read_bytes() == (cut.parent / "revision").read_bytes(), "mixed runs")
    first, second, cold = recover(incident)
    if args.boot:
        boot(incident.resolve(), args.out.resolve(), first, second, cut.resolve())
    audit(args.out, first, second, cold)
    check_root(cut, args.out)
