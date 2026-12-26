"""Independently check the 14029/3 interrupted reply file and cold recovery."""
import argparse
import gzip
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from audit import Model, NAMES, RESULT, STEP, plan, require, root_file
from layout import root_allocation
from journal.run import Guest


def boot(folder, out):
    out.mkdir(parents=True)
    sha = (folder / "revision").read_text().strip()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", sha, "src"]))
        with (out / "build.log").open("wb") as f:
            subprocess.run(["make", "-j4", "ARCH=loongarch", "kernel/kernel"], cwd=src,
                           stdout=f, stderr=subprocess.STDOUT, check=True)
        disk = Path(tmp) / "cut.img"
        root = (folder / "root.img").read_bytes()
        fat = gzip.decompress((folder / "fat.gz").read_bytes())
        require(hashlib.sha256(fat).hexdigest() == (folder / "fat.sha256").read_text().strip(), "FAT")
        volumes = (folder / "ext2.img").read_bytes() + fat
        disk.write_bytes(root + volumes)
        (out / "before.sha256").write_text(hashlib.sha256(root + volumes).hexdigest() + "\n")
        with Guest("loongarch", src / "kernel/kernel", disk, out / "cold.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            g.shell("fsmodel cold 1")
        data = disk.read_bytes()
        require(data[len(root):] == volumes, "extra volume changed")
        (out / "after.img").write_bytes(data[:len(root)])


def audit(folder, out):
    cut = (folder / "root.img").read_bytes()
    after = (out / "after.img").read_bytes()
    require(len(cut) == len(after) == 2000 * 1024, "root size")
    volumes = (folder / "ext2.img").read_bytes() + gzip.decompress((folder / "fat.gz").read_bytes())
    require(hashlib.sha256(cut + volumes).hexdigest() == (out / "before.sha256").read_text().strip(),
            "different input")
    driver = (folder / "model50.log").read_text()
    require("timed out waiting" in driver and driver.endswith("/14029-3/live.log\nEXIT:1\n"),
            "original command did not time out as expected")
    live = (folder / "live.log").read_text()
    cold = (out / "cold.log").read_text()
    for s in (live, cold):
        require(s.startswith("qemu-system-loongarch64 ") and " -smp 3 " in s and
                "init: required svcfs ready" in s and not any(x in s for x in ("panic:", "FAIL", "kerneltrap")), "boot")
    swaps = re.findall(r"^replace 1 (\d+ \d+) \d+ \d+$", live, re.M)
    require("$ fsmodel live 1\n" in live and swaps == ["256 4", "512 3", "768 4"] and
            "fsmodel live 1 bytes=" not in live, "cut point")
    m, results = Model(1), bytearray()
    for i, (op, a, b, n) in enumerate(STEP.iter_unpack(plan(14029))):
        rc, data = m.apply(i, op.decode(), a, b, n)
        results += RESULT.pack(rc) + data
    ino, prefix, _ = root_file(cut, "live1")
    require(len(results) == 28457 and prefix == results[:4096], "wrong reply prefix")
    receipt = struct.unpack_from("<IIQIIII", cut, 1024 + 64)
    require(receipt[:2] == (0x31525746, 1) and receipt[2] != 0 and
            receipt[3:] == (ino, 3072, 1024, 1024), "receipt")
    expected = bytearray()
    for i in range(NAMES):
        data = m.files.get(i)
        expected += RESULT.pack(-1) if data is None else RESULT.pack(len(data)) + data
    for disk in (cut, after):
        root_allocation(disk)
        require(root_file(disk, "steps")[1] == plan(14029), "different operations")
        require(root_file(disk, "live1")[1] == prefix, "interrupted file grew or shrank")
        entries = {name.rstrip(b"\0") for ino, name in struct.iter_unpack("<H14s", root_file(disk, ".")[1])
                   if ino}
        for name in range(NAMES):
            require((f"q{name}".encode() in entries) == (name in m.files), "directory membership")
        for name, data in m.files.items():
            require(root_file(disk, f"q{name}")[1] == data, f"q{name}")
        require(root_file(disk, "q1")[0] == root_file(disk, "q5")[0], "link identity")
    require(f"$ fsmodel cold 1\nfsmodel cold 1 bytes={len(expected)}\n$ " in cold, "cold command")
    require(root_file(after, "cold1")[1] == expected, "rebooted contents")
    print("Incomplete live1:", len(prefix), "of", len(results), "bytes; cold1 verified", len(expected),
          "bytes, six names, q1/q5 same inode")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cut", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--boot", action="store_true")
    opt = ap.parse_args()
    if opt.boot:
        boot(opt.cut.resolve(), opt.out.resolve())
    audit(opt.cut, opt.out)
