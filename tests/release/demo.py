#!/usr/bin/env python3
"""Run the recording sequence on two stock kernels, twice on each disk."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from journal.run import Guest


def expect(guest, command, marker=None):
    trace = guest.shell(command).decode()
    print(trace, end="", flush=True)
    if marker is None:
        if trace != command + "\n$ ":
            raise ValueError(guest.serial)
    elif marker + "\n" not in trace:
        raise ValueError(guest.serial)
    return trace


def boot(arch, src, log, first):
    with Guest(arch, src / "kernel/kernel", src / "fs.img", log, cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        banner = guest.output.decode()
        print(banner, end="", flush=True)
        for name in ("svcconsole", "svcblock", "svcfs"):
            if f"init: required {name} ready" not in banner:
                raise ValueError(log)
        if first:
            expect(guest, "blkprobe", "blkprobe: PASS")
        for fs, folder, dev in (("ext2", "/mnt", 2), ("fat32", "/fat", 3)):
            if first:
                expect(guest, "mkdir " + folder)
            expect(guest, f"mount {fs} {folder}", f"mount: {fs} on {folder} dev {dev}")
        if first:
            expect(guest, "echo proj7 > /rootdemo")
            expect(guest, "cat /rootdemo > /mnt/demo")
            expect(guest, "cat /mnt/demo > /fat/demo")
            trace = expect(guest, "blkfault", "blkfault: PASS")
            pids = re.findall(r"blkfault: (?:old|new)=(\d+) magic=0x10203040", trace)
            if len(pids) != 2 or pids[0] == pids[1]:
                raise ValueError(log)
        for path in ("/rootdemo", "/mnt/demo", "/fat/demo"):
            trace = expect(guest, "cat " + path, "proj7")
            if trace.splitlines()[1:] != ["proj7", "$ "]:
                raise ValueError(log)
        print()


def demo(arch, out):
    out.mkdir()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(ROOT / "src", src)
        with (out / "build.log").open("wb") as log:
            for args in (["clean"], ["-j4", f"ARCH={arch}", "kernel/kernel", "fs.img"]):
                subprocess.run(["make", *args], cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
        for first in (True, False):
            boot(arch, src, out / ("live.log" if first else "cold.log"), first)
    print(arch, "three volumes, block service replacement and cold boot PASS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    for arch in ("riscv", "loongarch"):
        demo(arch, args.output.resolve() / arch)
