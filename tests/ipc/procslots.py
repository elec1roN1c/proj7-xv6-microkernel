"""Compare slot reuse on production kernels and count process locks separately."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

CONTROL = "2f35705a05ab12e5d2aeeffa84e55cddb57cca50"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def build(arch, rev, out):
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   rev + "^{commit}"], text=True).strip()
    out.mkdir(parents=True)
    (out / "revision").write_text(sha + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", sha, "src"]))
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "procslots.c", src / "user/procslots.c")
        (src / "user/_slotdata").write_bytes(bytes((i*37+j) % 251 for j in range(2) for i in range(1024)))
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", HERE / "slotcount.mk",
                            f"ARCH={arch}", "UPROGS=user/_init user/_sh user/_procslots user/_slotdata",
                            "kernel/kernel", "kernel/kernel-slotcount", "fs.img"],
                           cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
        for cpus in (1, 3, 8):
            with Guest(arch, src/"kernel/kernel", src/"fs.img", out/f"cpu{cpus}.log", cpus=cpus) as g:
                g.wait_for(b"\n$ ")
                for _ in range(2):
                    require(b"procslots PASS" in g.shell("procslots"), g.serial)
            print(arch, sha[:7], cpus, "recycled twice", flush=True)
        with Guest(arch, src/"kernel/kernel-slotcount", src/"fs.img", out/"count.log") as g:
            g.wait_for(b"\n$ ")
            for _ in range(3):
                require(b"procslots reads PASS" in g.shell("procslots locks"), g.serial)


def check(out, arch):
    for cpus in (1, 3, 8):
        log = (out / f"cpu{cpus}.log").read_text()
        require(f"qemu-system-{arch}64 " in log and f"-smp {cpus} " in log and
                "kernel-slotcount" not in log and
                log.count("procslots PASS full 56 recycled 28 reaped 84\n") == 2 and
                not re.search("FAIL|panic:|kerneltrap", log), (out, cpus))
        events = re.findall(r"procslots replace (\d+) (\d+) (\d+)", log)
        require([role for role, _, _ in events] == ["4", "3", "4", "3"], events)
        seen = {}
        for role, old, new in events:
            require(old == seen.get(role, old) and int(new) > int(old) > 0, events)
            seen[role] = new
    log = (out / "count.log").read_text()
    counts = [int(n) for n in re.findall(r"^procslots reads 128 locks (\d+)$", log, re.M)]
    require(f"qemu-system-{arch}64 " in log and "-smp 1 " in log and "kernel-slotcount" in log and
            len(counts) == 3 and min(counts) >= 128 and log.count("procslots reads PASS\n") == 3
            and not re.search("FAIL|panic:|kerneltrap", log), out)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", metavar="CANDIDATE")
    args = parser.parse_args()
    pins = set()
    for arch in ("riscv", "loongarch"):
        base, current = (args.out.resolve() / arch / tag for tag in ("before", "after"))
        if args.build:
            build(arch, CONTROL, base)
            build(arch, args.build, current)
        require((base / "revision").read_text().strip() == CONTROL, base)
        pins.add((current / "revision").read_text().strip())
        old, new = check(base, arch), check(current, arch)
        require(max(new) < min(old), (arch, old, new))
        print(arch, "128 service replies per interval. Process lock calls:", old, "->", new)
    require(len(pins) == 1 and CONTROL not in pins and re.fullmatch("[0-9a-f]{40}", next(iter(pins))), pins)
