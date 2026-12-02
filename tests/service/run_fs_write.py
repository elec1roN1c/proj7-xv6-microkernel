"""Check an ordinary root-file write across a lost reply from the registered svcfs."""

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from fs_write_trace import check_read_control, check_trace

def exercise(arch, kernel, normal, fixture, out):
    out.mkdir()
    disk = out / "disk.img"
    shutil.copyfile(fixture, disk)
    for stage, image in (("run", kernel), ("check", normal)):
        with Guest(arch, image, disk, out / f"{stage}.log", cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            output = guest.shell(f"fswcheck {stage}").decode().replace("\r", "")
            if "fswcheck: FAIL" in output or output.splitlines().count(f"fswcheck: {stage} PASS") != 1:
                raise ValueError(f"{stage} failed; see {guest.serial}")
            if stage == "run":
                live = output
    return live


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path, help="new directory for disks, serial and build logs")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-fswrite-") as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(HERE.parents[1] / "src", src, symlinks=True,
                        ignore=shutil.ignore_patterns("*.img", "*.o", "*.d", "*.sym", "*.asm", ".arch-*"))
        make = ["make", "-C", str(src), "-f", "Makefile", "-f", str(HERE / "fswrite.mk"), f"ARCH={args.arch}"]
        with (out / "build.log").open("wb") as log:
            for targets in (["clean"], ["-j4", "kernel/kernel", "kernel/kernel-fswreadtrace",
                                         "kernel/kernel-fswtrace", "fs.img"]):
                subprocess.run(make + targets, stdout=log, stderr=subprocess.STDOUT, check=True)
        normal = src / "kernel/kernel"
        fixture = src / "fs.img"
        exercise(args.arch, normal, normal, fixture, out / "ordinary")
        print(f"{args.arch}: ordinary write/dup and same-disk reboot PASS", flush=True)
        control = exercise(args.arch, src / "kernel/kernel-fswreadtrace", normal, fixture, out / "read-control")
        check_read_control(control)
        print(f"{args.arch}: in-flight read, supervisor restart and same-disk reboot PASS", flush=True)
        live = exercise(args.arch, src / "kernel/kernel-fswtrace", normal, fixture, out / "observed")
        if not check_trace(live):
            print(f"{args.arch}: NOT REACHED: svcfs received the fixture read but no tail WRITE")
            return 2
        print(f"{args.arch}: svcfs reply loss, supervised recovery and ordinary reboot PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
