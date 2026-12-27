#!/usr/bin/env python3
"""Check upstream inputs, exercise stock guests and replay their raw results."""
import argparse
import lzma
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from journal.run import Guest
from stream_write.audit import require, root_file
from fs_model.layout import root_allocation
from cut import check_cut, pause_first_boot

ARCHES = ("riscv", "loongarch")
PIN = ROOT / "tests/evidence/proj7-acceptance-1226/version"


def inputs():
    for line in (HERE / "inputs.git").read_text().splitlines():
        sha, name = line.split()
        path = (HERE if name == "test-xv6.py" else ROOT / "src") / name
        actual = subprocess.check_output(["git", "hash-object", "--no-filters", path], text=True)
        require(actual.strip() == sha, f"rev5 input changed: {name}")


def exercise(arch, src, out):
    image = src / "fs.img"
    with Guest(arch, src / "kernel/kernel", image, out / f"{arch}-stress.txt", cpus=3) as q:
        q.wait_for(b"\n$ ")
        q.shell("forktest")
        q.shell("stressfs")
    with image.open("rb") as disk:
        (out / f"{arch}-root.xz").write_bytes(lzma.compress(disk.read(2000 * 1024)))

    # grind runs indefinitely. Both worker streams must make observable progress.
    with Guest(arch, src / "kernel/kernel", image, out / f"{arch}-cold.txt", cpus=3) as q:
        q.wait_for(b"\n$ ")
        for n in range(5):
            q.shell(f"wc stressfs{n}")
        q.proc.stdin.write(b"grind\n")
        q.proc.stdin.flush()
        for mark in (b"A", b"B"):
            pos = q.output.rindex(b"\n$ ") + 3
            for _ in range(4):
                q.wait_for(mark, pos)
                pos = q.output.index(mark, pos) + 1


def replay(arch, out, witnessed=False):
    def read(test):
        return (out / f"{arch}-{test}.txt").read_text()

    crash = read("crash")
    phases = crash.split("Test recovery of an orphaned file")
    require(len(phases) == 3 and "FAIL" not in crash and
            all(p.splitlines().count("OK") == 1 for p in phases) and
            re.search(r"^recovering tail .*?^f5\s+\d+.*?^OK$", phases[0], re.M | re.S) and
            all(re.search(r"^wait for kill and reclaim.*?^ireclaim: orphaned inode \d+\nOK$",
                          p, re.M | re.S) for p in phases[1:]), f"{arch}: crash")
    if witnessed:
        before, after = (lzma.decompress((out / f"{arch}-{phase}.xz").read_bytes())
                         for phase in ("cut", "recovered"))
        print(arch, "journal replay verified", check_cut(before, after, crash))
    stress = read("stress")
    cold = read("cold")
    require("fork test OK\n$ stressfs\nstressfs starting" in stress and
            "panic:" not in stress + cold, f"{arch}: fork/stress")
    disk = lzma.decompress((out / f"{arch}-root.xz").read_bytes())
    root_allocation(disk)
    for n in range(5):
        name = f"stressfs{n}"
        require(root_file(disk, name)[1] == b"a" * 10240, f"{arch}: {name} data")
        require(f"$ wc {name}\n0 1 10240 {name}\n$ " in cold, f"{arch}: {name} cold read")
    marks = cold.partition("$ grind\n")[2]
    require(re.fullmatch("[AB]+", marks) and min(marks.count("A"), marks.count("B")) >= 4,
            f"{arch}: grind progress")
    print(arch, "rev5 crash OK x3, forktest OK, stressfs 5 x 10240 B, grind", marks)


def run(arch, out):
    with tempfile.TemporaryDirectory() as work:
        src = Path(work) / "src"
        shutil.copytree(ROOT / "src", src)
        env = dict(os.environ, ARCH=arch)
        with (out / f"{arch}-build.txt").open("wb") as log:
            for args in (["clean"], ["-j4", "kernel/kernel", "fs.img"]):
                subprocess.run(["make", *args], cwd=src, env=env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
        exercise(arch, src, out)
        # Upstream crash resets fs.img before each case, independently of stressfs.
        with (src / "Makefile").open("a") as make:
            make.write("\nqemu: QEMUOPTS += -qmp unix:rev5.qmp,server=on,wait=off\n")
        cmd = ["timeout", "110s", sys.executable, "-u", HERE / "test-xv6.py", "crash"]
        with (out / f"{arch}-crash.txt").open("wb") as log, subprocess.Popen(
                cmd, cwd=src, env=env, stdout=log, stderr=subprocess.STDOUT) as proc:
            with pause_first_boot(src) as (before, disk):
                (out / f"{arch}-cut.xz").write_bytes(lzma.compress(before))
                if proc.wait() != 0:
                    raise subprocess.CalledProcessError(proc.returncode, cmd)
                # Later orphan tests unlink fs.img. This descriptor still names
                # the disk the original test rebooted and listed.
                after = os.pread(disk.fileno(), len(before), 0)
                (out / f"{arch}-recovered.xz").write_bytes(lzma.compress(after))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", type=Path, help="run both guests in a new directory")
    mode.add_argument("--check", type=Path, help="replay a witnessed run including the cut and recovered disks")
    mode.add_argument("--rc3", action="store_true", help="replay RC3 instead of the RC2 control")
    args = parser.parse_args()
    inputs()
    if args.run or args.check or args.rc3:
        PIN = ROOT / "tests/evidence/proj7-rc3/version"
    out = args.run or args.check or (PIN.parent / "rev5" if args.rc3 else ROOT / "tests/evidence/proj7-rev5-1227")
    if args.run:
        out.mkdir()
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["bash", ROOT / "tests/release/check_export.sh", Path(d) / "check.git"],
                           check=True)
        shutil.copyfile(PIN, out / "version")
        for arch in ARCHES:
            run(arch, out)
    require((out / "version").read_bytes() == PIN.read_bytes(), "version differs")
    for arch in ARCHES:
        replay(arch, out, witnessed=bool(args.run or args.check))
