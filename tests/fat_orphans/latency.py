"""Time FAT unlink and last close without physical-write stops."""
import argparse
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import tempfile

from run import HERE, OFFSET, ordinary
from cost import LABELS, relabel
from audit import FatImage, fat_allocation, fat_file, log_ok, require
from baseline_compare.run import boot, digest

BASE = "2dc6a57439244b30887b230afbe802fc4dec8617"
MODES = ("before", "after", "legacy")
ORDERS = list(permutations(MODES))*2


def build(arch, out, rev, work):
    out.mkdir(parents=True)
    kernels = {}
    for label, commit in (("before", BASE), ("after", rev)):
        dest = work / label
        dest.mkdir()
        subprocess.run(["tar", "-xf", "-", "-C", dest], check=True,
                       input=subprocess.check_output(["git", "archive", commit, "src"]))
        src = dest / "src"
        shutil.copyfile(HERE / "cost.c", src / "user/orphan.c")
        cmd = ["make", "-j4", "ARCH="+arch, "UPROGS=user/_init user/_sh user/_orphan"]
        with (out / (label+".build.log")).open("wb") as log:
            subprocess.run(cmd + ["-f", "Makefile", "-f", HERE.parent / "ext2_lookup/test.mk",
                                  "kernel/kernel-depth"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            if label == "before":
                subprocess.run(cmd + ["fs.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
                disk = src / "fs.img"
        kernels[label] = src / "kernel/kernel-depth"
    ordinary(arch, kernels["before"], disk, out, "seed")
    kernels["legacy"] = kernels["after"]
    log = dict(before=BASE, after=rev, cpus=sorted(os.sched_getaffinity(0)),
               app=digest(disk.parent / "user/_orphan"), image=digest(disk),
               kernels={k: digest(v) for k, v in kernels.items()})
    (out / "build.json").write_text(json.dumps(log, indent=2)+"\n")
    trial = work / "trial.img"
    seed = disk.read_bytes()
    with (out / "samples").open("w") as rows:
        for r, order in enumerate(ORDERS, 1):
            for mode in order:
                image = bytearray(seed)
                if mode == "legacy":
                    relabel(image, OFFSET, LABELS["legacy"])
                trial.write_bytes(image)
                start = digest(trial)
                path = out / f"{r}-{mode}.log"
                with boot(arch, kernels[mode], trial, path, True, start) as guest:
                    require(b"orphan timed PASS" in guest.shell("orphan timed"), path)
                final = trial.read_bytes()[OFFSET:]
                print(r, mode, start, sha256(final).hexdigest(), file=rows, flush=True)


def audit(arch, out):
    log = json.loads((out / "build.json").read_text())
    require(log["before"] == BASE and log["kernels"]["legacy"] == log["kernels"]["after"]
            and log["kernels"]["before"] != log["kernels"]["after"], log)
    log_ok(arch, out / "seed.log", "seed", "orphan seed PASS\n$ ")
    seed = FatImage(out / "seed.gz")
    fat_allocation(seed)
    result = bytearray(seed.data)
    for size in (1, 2, 8):
        name = f"C{size}"
        _, payload, chain = fat_file(seed, name)
        require(payload == bytes([size])*(512*size), name)
        result[seed.start+seed.data[seed.start:seed.start+512].index(name.encode().ljust(11))] = 0xe5
        for base in (seed.fat, (seed.fat+seed.start)//2):
            for c in chain:
                result[base+4*c:base+4*c+4] = bytes(4)
    end = sha256(result).hexdigest()
    relabel(result, 0, LABELS["legacy"])
    legacy = sha256(result).hexdigest()
    rows = (out / "samples").read_text().splitlines()
    require(len(rows) == len(ORDERS)*3, out)
    starts = {}
    samples = {n: {m: [] for m in MODES} for n in (1, 2, 8)}
    for r, order in enumerate(ORDERS, 1):
        for mode in order:
            i, m, start, final = rows.pop(0).split()
            require((i, m) == (str(r), mode) and start == starts.setdefault(m, start)
                    and final == (legacy if m == "legacy" else end), (r, m))
            s = log_ok(arch, out / f"{r}-{m}.log", "timed", "orphan timed PASS\n$ ")
            raw = re.findall(r"^ticks (\d+) (\d+) (\d+)$", s, re.M)
            require([int(x[0]) for x in raw] == [1, 2, 8], m)
            for n, unlink, close in raw:
                a, b = int(unlink), int(close)
                require(min(a, b) > 0 and max(a, b) < 2**31, (a, b))
                samples[int(n)][m].append((a, b, a+b))
    require(starts["before"] == starts["after"] == log["image"] != starts["legacy"], starts)
    for n, modes in samples.items():
        for j, phase in enumerate(("unlink", "close", "sum")):
            ticks = {m: [v[j] for v in values] for m, values in modes.items()}
            change = median(b/a - 1 for a, b in zip(ticks["before"], ticks["after"]))
            print(arch, n, phase, "ticks", *(median(ticks[m]) for m in MODES), f"{change:+.2%}")
    return log["after"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--build")
    args = ap.parse_args()
    pin = None
    if args.build:
        pin = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                       args.build + "^{commit}"], text=True).strip()
    for arch in ("riscv", "loongarch"):
        out = args.folder / arch
        if args.build:
            with tempfile.TemporaryDirectory() as tmp:
                build(arch, out, pin, Path(tmp))
        rev = audit(arch, out)
        require(re.fullmatch("[0-9a-f]{40}", rev) and rev == (pin or rev), out)
        pin = rev
