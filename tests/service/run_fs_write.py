"""Check an ordinary root-file write across a lost reply from the registered svcfs."""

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

READ_INODE = 1
WRITE, STATUS, ACK = 0x4602, 0x4603, 0x4604


def require(ok, message):
    if not ok:
        raise ValueError(message)


def one(items, label):
    require(len(items) == 1, f"expected one {label}, found {len(items)}")
    return items[0]


def check_trace(output):
    begin = one(re.findall(r"^fswcheck: begin pid=(\d+) fs=(\d+) ino=(\d+)$", output, re.M), "begin")
    end = one(re.findall(r"^fswcheck: end ret=(-?\d+) fs=(\d+)$", output, re.M), "end")
    app, old, inode = map(int, begin)
    ret, new = map(int, end)
    require(ret == 4 and min(old, new, app, inode) > 0, "invalid guest result or identity")
    events = []
    for line in output.splitlines():
        if line.startswith("fswtrace: "):
            _, kind, *fields = line.split()
            values = {k: int(v) for k, v in (field.split("=") for field in fields)}
            events.append((kind, values))

    def matching(kind, **fields):
        return [(i, e) for i, (k, e) in enumerate(events)
                if k == kind and all(e.get(key) == val for key, val in fields.items())]

    require(matching("recv", app=app, fs=old, op=READ_INODE, id=inode, off=0, len=4),
            "missing positive control: svcfs did not receive the fixture read")
    tail = dict(app=app, op=WRITE, off=4, len=4)
    writes = matching("recv", **tail)
    if not writes:
        require(not matching("cut") and old == new, "unexpected service change without a target WRITE")
        return False
    wi, write = one(writes, "tail WRITE delivery")
    rid = write["id"]
    require(write["fs"] == old and rid >> 32 and new != old, "WRITE identity or FS replacement missing")
    ci, _ = one(matching("cut", fs=old, id=rid, result=4, **tail), "dropped successful reply")
    ri, restart = one(matching("restart", role=4), "supervisor restart approval")
    require(ci < ri and restart["supervisor"] > 0, "missing supervisor approval after fault")
    target = dict(app=app, fs=new, id=rid, off=4, len=4)
    si, _ = one(matching("recv", op=STATUS, **target), "replacement STATUS")
    sr, _ = one(matching("reply", op=STATUS, result=4, **target), "committed STATUS result")
    ai, _ = one(matching("recv", op=ACK, **target), "replacement ACK")
    ar, _ = one(matching("reply", op=ACK, result=4, **target), "successful ACK")
    ni, follow = one(matching("recv", fs=new, app=app, op=WRITE, off=8, len=1), "alias WRITE")
    require(wi < ci < si < sr < ai < ar < ni, "unexpected recovery request/reply order")
    require(follow["id"] > rid and follow["id"] >> 32 == rid >> 32, "alias open identity changed")
    return True


def exercise(arch, kernel, normal, fixture, out):
    out.mkdir()
    disk = out / "disk.img"
    shutil.copyfile(fixture, disk)
    for stage, image in (("run", kernel), ("check", normal)):
        with Guest(arch, image, disk, out / f"{stage}.log", cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            output = guest.shell(f"fswcheck {stage}").decode().replace("\r", "")
            require("fswcheck: FAIL" not in output and output.splitlines().count(f"fswcheck: {stage} PASS") == 1,
                    f"{stage} failed; see {guest.serial}")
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
            for targets in (["clean"], ["-j4", "kernel/kernel", "kernel/kernel-fswtrace", "fs.img"]):
                subprocess.run(make + targets, stdout=log, stderr=subprocess.STDOUT, check=True)
        normal = src / "kernel/kernel"
        fixture = src / "fs.img"
        exercise(args.arch, normal, normal, fixture, out / "ordinary")
        print(f"{args.arch}: ordinary write/dup and same-disk reboot PASS", flush=True)
        live = exercise(args.arch, src / "kernel/kernel-fswtrace", normal, fixture, out / "observed")
        if not check_trace(live):
            print(f"{args.arch}: NOT REACHED: svcfs received the fixture read but no tail WRITE")
            return 2
        print(f"{args.arch}: svcfs reply loss, supervised recovery and ordinary reboot PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
