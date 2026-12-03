#!/usr/bin/env python3
"""Compare cached root reads through the kernel VFS and svcfs on the same candidate."""
import argparse
import csv
import io
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
CANDIDATE = "cf1935d774f7d2b80e30cf81960e8150ac46f8be"
KERNEL_READ = "b1697e4043b5abb271a6c1b5bb63d0d3aaa327e6"
CHUNKS = (512, 1024)
SCANS = 1000

sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def git(*args):
    return subprocess.check_output(["git", "-C", str(REPO), *args])


def build(arch, work, out):
    archive = git("archive", CANDIDATE, "src")
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(work, filter="data")
    src = work / "src"
    # Use the existing vfsbench image slot in both variants.
    shutil.copyfile(HERE / "vfsbench.c", src / "user/vfsbench.c")
    make = ["make", "-C", str(src), "-j4", f"ARCH={arch}"]
    kernel = src / "kernel/kernel"
    kernels = {name: work / f"kernel-{name}" for name in ("svcfs", "vfs")}
    with (out / "build.log").open("wb") as log:
        subprocess.run([*make, "kernel/kernel", "fs.img"], check=True,
                       stdout=log, stderr=subprocess.STDOUT)
        shutil.copyfile(kernel, kernels["svcfs"])
        (src / "kernel/file.c").write_bytes(git("show", f"{KERNEL_READ}:src/kernel/file.c"))
        subprocess.run([*make, "kernel/kernel"], check=True, stdout=log,
                       stderr=subprocess.STDOUT)
        shutil.copyfile(kernel, kernels["vfs"])
    return kernels, src / "fs.img"


def measure(arch, kernel, image, work, logfile):
    disk = work / "disk.img"
    shutil.copyfile(image, disk)
    with Guest(arch, kernel, disk, logfile, cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        if b"init: required svcfs ready" not in guest.output:
            raise RuntimeError(f"missing svcfs in comparison build: {logfile}")
        if guest.shell("vfsbench prepare") != b"vfsbench prepare\nvfsbench: fixture ready\n$ ":
            raise RuntimeError(f"fixture setup failed: {logfile}")
        for size in CHUNKS:
            command = f"vfsbench {size} {SCANS}"
            start = time.monotonic()
            output = guest.shell(command).decode()
            elapsed = time.monotonic() - start
            expected = rf"{command}\nvfsbench: PASS bytes_per_scan=16384 chunk={size} scans={SCANS} ticks=(\d+)\n\$ "
            match = re.fullmatch(expected, output)
            if not match:
                raise RuntimeError(f"unexpected benchmark result: {logfile}")
            yield size, int(match[1]), f"{elapsed:.6f}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=pathlib.Path)
    parser.add_argument("--pairs", type=int, default=5)
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error("--pairs must be positive")
    args.output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-read-bench-") as tmp:
        work = pathlib.Path(tmp)
        kernels, image = build(args.arch, work, args.output)
        with (args.output / "measurements.csv").open("w", newline="") as result:
            writer = csv.writer(result)
            writer.writerow(["arch", "pair", "path", "chunk_bytes", "scans", "bytes_per_scan",
                             "guest_ticks", "host_seconds"])
            for pair in range(1, args.pairs + 1):
                order = ("vfs", "svcfs") if pair % 2 else ("svcfs", "vfs")
                for path in order:
                    logfile = args.output / f"{pair:02d}-{path}.log"
                    for size, ticks, elapsed in measure(args.arch, kernels[path], image, work, logfile):
                        writer.writerow([args.arch, pair, path, size, SCANS, 16384, ticks, elapsed])
                        result.flush()
                print(f"{args.arch} pair {pair}/{args.pairs}: PASS", flush=True)


if __name__ == "__main__":
    main()
