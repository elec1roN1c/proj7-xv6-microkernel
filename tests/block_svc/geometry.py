"""Compare device sector counts with the raw image, before and after driver replacement."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from journal.run import Guest

BEFORE = "ab443e78f17572585e65e485bc237f0fa233c876"
SECTORS = (2000 + 4096 + 65536) * 2


def run(arch, out, candidate):
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        image = work / "seed.img"
        for label, rev in (("before", BEFORE), ("after", candidate)):
            build = work / label
            build.mkdir()
            subprocess.run(["tar", "-xf", "-", "-C", build], check=True,
                           input=subprocess.check_output(["git", "archive", rev, "src"]))
            src = build / "src"
            targets = ["kernel/kernel"]
            if label == "before":
                targets += ["fs.img"]
            with (out / (label + ".build")).open("wb") as log:
                subprocess.run(["make", "-j4", "ARCH=" + arch,
                                "UPROGS=user/_init user/_sh user/_blkprobe user/_blkfault",
                                *targets], check=True, cwd=src, stdout=log, stderr=subprocess.STDOUT)
            if label == "before":
                (src / "fs.img").rename(image)
                if image.stat().st_size != SECTORS * 512:
                    raise ValueError(image)
            for size in (SECTORS, SECTORS + 37):
                disk = work / "run.img"
                shutil.copyfile(image, disk)
                with disk.open("r+b") as f:
                    f.truncate(size * 512)
                name = out / f"{label}-{size}"
                meta = f"{rev} {disk.stat().st_size} {hashlib.sha256(disk.read_bytes()).hexdigest()}"
                name.with_suffix(".txt").write_text(meta + "\n")
                with Guest(arch, src / "kernel/kernel", disk, name.with_suffix(".log"), cpus=3) as g:
                    g.wait_for(b"\n$ ")
                    for cmd in ("blkprobe", "blkfault", "blkprobe"):
                        if (cmd + ": PASS\n").encode() not in g.shell(cmd):
                            raise ValueError((name, cmd))


def audit(arch, out, candidate):
    for size in (SECTORS, SECTORS + 37):
        hashes = set()
        for label, rev in (("before", BEFORE), ("after", candidate)):
            name = out / f"{label}-{size}"
            meta = name.with_suffix(".txt").read_text().split()
            if meta[:2] != [rev, str(size * 512)] or not re.fullmatch("[0-9a-f]{64}", meta[2]):
                raise ValueError(name)
            hashes.add(meta[2])
            s = name.with_suffix(".log").read_text()
            old = re.findall(r"^blkfault: old=(\d+) magic=0x10203040$", s, re.M)
            new = re.findall(r"^blkfault: new=(\d+) magic=0x10203040$", s, re.M)
            rows = re.findall(r"^blkprobe: service=(\d+) capacity=(\d+) sectors$", s, re.M)
            expect = "0" if arch == "loongarch" and label == "before" else str(size)
            if (not s.startswith(f"qemu-system-{arch}64 ") or " -smp 3 " not in s or
                    f"/{label}/src/kernel/kernel " not in s or
                    re.findall(r"^\$ (\w+)$", s, re.M) != ["blkprobe", "blkfault", "blkprobe"] or
                    re.search("FAIL|failed|panic:|kerneltrap", s) or s.count("blkprobe: PASS") != 2 or
                    s.count("blkfault: PASS") != 1 or len(old) != 1 or len(new) != 1 or
                    not int(new[0]) > int(old[0]) > 0 or
                    rows != [(old[0], expect), (new[0], expect)]):
                raise ValueError((name, rows))
            print(arch, label, size, "sectors, reported", expect, "at PIDs", *old, *new)
        if len(hashes) != 1:
            raise ValueError("different images")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--build", metavar="REV")
    opt = ap.parse_args()
    out = opt.out.resolve()
    if opt.build:
        out.mkdir(parents=True)
        sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                       opt.build + "^{commit}"], text=True)
        (out / "revision").write_text(sha)
        for arch in ("riscv", "loongarch"):
            run(arch, out / arch, sha.strip())
    candidate = (out / "revision").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40}", candidate) or candidate == BEFORE:
        raise ValueError("revision")
    for arch in ("riscv", "loongarch"):
        audit(arch, out / arch, candidate)
