"""Compare two printf implementations on one kernel, disk and benchmark object."""
import argparse
import csv
from itertools import permutations
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from console import measure
from run import Guest, HERE, digest, require

OLD = "cb571d2089023ae389ac78c9047903e88b8bde95"
NEW = "a90d30dd8a90f1b856ea7609bc2a42aadddd1648"
PROGRAMS = ("fmtold", "fmtnew")
SIZES = (1, 64, 4096)


def build(arch, src, out):
    repo = HERE.parents[1]
    data = subprocess.check_output(["git", "archive", NEW, "src"], cwd=repo)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(src.parent, filter="data")
    old = subprocess.check_output(["git", "show", f"{OLD}:src/user/printf.c"], cwd=repo)
    (src / "user/oldprintf.c").write_bytes(old)
    shutil.copyfile(HERE / "fmtbench.c", src / "user/fmtnew.c")
    with (src / "Makefile").open("a") as makefile:
        makefile.write("""
user/_fmtold: user/fmtnew.o $(subst user/printf.o,user/oldprintf.o,$(ULIB)) $(USER_LD)
	$(LD) $(LDFLAGS) -T $(USER_LD) -o $@ $(filter %.o,$^)
""")
    with (out / "build.log").open("wb") as log:
        for targets in (["clean"], ["-j4", "UPROGS=user/_init user/_sh user/_fmtold user/_fmtnew",
                                     "kernel/kernel", "fs.img"]):
            subprocess.run(["make", f"ARCH={arch}", *targets], cwd=src, check=True,
                           stdout=log, stderr=subprocess.STDOUT)
    files = ["kernel/kernel", "fs.img", "user/fmtnew.o", "user/printf.c",
             "user/oldprintf.c", "user/_fmtnew", "user/_fmtold"]
    hashes = {f: digest(src / f) for f in files}
    require(hashes["user/_fmtnew"] != hashes["user/_fmtold"], "identical binaries")
    config = dict(arch=arch, old=OLD, new=NEW, cpus=sorted(os.sched_getaffinity(0)), hashes=hashes)
    (out / "build.json").write_text(json.dumps(config, indent=2) + "\n")
    return hashes["fs.img"]


def redirect(guest):
    start = len(guest.output)
    guest.proc.stdin.write(b"fmtnew test\n")
    guest.proc.stdin.flush()
    guest.wait_for(b"input> ", start)
    guest.proc.stdin.write(b"ok\n")
    guest.proc.stdin.flush()
    guest.wait_for(b"\n$ ", start)
    require(guest.output[start:] == b"fmtnew test\ninput> ok\nredirect PASS\n$ ", guest.serial)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        src = Path(tmp) / "src"
        sha = build(arch, src, out)
        disk = Path(tmp) / "trial.img"
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow("round slot program bytes_per_printf host_ns guest_ticks".split())
        for rnd, sizes in enumerate(permutations(SIZES), 1):
            order = PROGRAMS if rnd % 2 else PROGRAMS[::-1]
            for slot, program in enumerate(order, 1):
                shutil.copyfile(src / "fs.img", disk)
                require(digest(disk) == sha, "disk mismatch")
                log = out / f"{rnd}-{program}.log"
                with Guest(arch, src / "kernel/kernel", disk, log, cpus=3) as g:
                    g.wait_for(b"\n$ ")
                    require(b"init: required svcfs ready" in g.output, log)
                    for size in sizes:
                        ns, ticks = measure(g, size, program)
                        writer.writerow([rnd, slot, program, size, ns, ticks])
                        print(arch, rnd, program, size, ns, ticks, flush=True)
                    if program == "fmtnew":
                        redirect(g)
                    f.flush()


if __name__ == "__main__":
    main()
