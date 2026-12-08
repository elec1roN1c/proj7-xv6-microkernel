"""Measure fixed-size ordinary root-file writes and verify each disk after reboot."""
import argparse
import csv
import hashlib
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

BASE = "1314167b01c09b8a266067aae64c6af5747d1de0"


def receipt_bytes(image):
    with image.open("rb") as disk:
        disk.seek(1024 + 64)  # B's single 32-byte receipt in the xv6 superblock.
        return disk.read(32)


def measure(arch, kernel, fixture, disk, logs, clients, receipt_before_reboot=None, write_log=None,
            phase_profile=False):
    shutil.copyfile(fixture, disk)
    with Guest(arch, kernel, disk, logs.with_suffix(".log"), cpus=3, write_log=write_log) as guest:
        guest.wait_for(b"\n$ ")
        if guest.shell("writebench prepare") != b"writebench prepare\nwritebench: prepared\n$ ":
            raise RuntimeError(f"fixture setup failed: {logs}")
        start = time.monotonic_ns()
        raw = guest.shell(f"writebench run {clients}")
        elapsed = time.monotonic_ns() - start
        if phase_profile:
            raw = re.sub(rb"^wbphase [^\n]*\n", b"", raw, flags=re.M)
        expected = rf"writebench run {clients}\nwritebench: clients={clients} writes=256 bytes=1024 ticks=(\d+)\n\$ "
        result = re.fullmatch(expected, raw.decode())
        if not result:
            raise RuntimeError(f"missing successful workload: {logs}")
    if receipt_before_reboot is not None:
        receipt_before_reboot.write_bytes(receipt_bytes(disk))
    with Guest(arch, kernel, disk, logs.with_suffix(".reboot.log"), cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        raw = guest.shell(f"writebench check {clients}")
        if raw.decode() != f"writebench check {clients}\nwritebench: verified clients={clients}\n$ ":
            raise RuntimeError(f"reboot verification failed: {logs}")
    return int(result[1]), elapsed


def build(arch, candidate, work, log_path, patch=None):
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   candidate + "^{commit}"], text=True).strip()
    archive = subprocess.check_output([*git, "archive", sha, "src"])
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        files.extractall(work, filter="data")
    if patch is not None:
        subprocess.run(["git", "apply", str(patch)], cwd=work, check=True)
    src = work / "src"
    # Add the benchmark to the private guest image only.
    shutil.copyfile(HERE / "writebench.c", src / "user/writebench.c")
    overlay = work / "bench.mk"
    overlay.write_text("UPROGS += user/_writebench\nfs.img: user/_writebench\n"
                       "user/_writebench: private LDFLAGS += --strip-debug\n")
    with log_path.open("wb") as log:
        subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(overlay), f"ARCH={arch}",
                        "kernel/kernel", "fs.img"], cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
    image = src / "fs.img"
    with image.open("rb") as disk:
        image_sha = hashlib.file_digest(disk, "sha256").hexdigest()
    return sha, src / "kernel/kernel", image, image_sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", default=BASE)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-writebench-") as tmp:
        work = Path(tmp)
        sha, kernel, image, image_sha = build(args.arch, args.candidate, work, out / "build.log")
        with (out / "samples.csv").open("w", newline="") as data:
            csvout = csv.writer(data, lineterminator="\n")
            csvout.writerow(["candidate", "image_sha256", "arch", "round", "clients", "writes",
                             "bytes", "guest_ticks", "host_ns"])
            for rnd in range(1, 6):
                for clients in ((1, 2) if rnd % 2 else (2, 1)):
                    ticks, elapsed = measure(args.arch, kernel, image, work / "trial.img",
                                             out / f"round-{rnd}-{clients}", clients)
                    csvout.writerow([sha, image_sha, args.arch, rnd, clients, 256, 1024, ticks, elapsed])
                    data.flush()
                print(f"{args.arch} round {rnd}/5 verified", flush=True)


if __name__ == "__main__":
    main()
