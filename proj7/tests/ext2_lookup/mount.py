"""Measure warm mount and unmount on identical images, then replay guest timer samples."""
import argparse
from itertools import permutations
import json
from pathlib import Path
import re
import shutil
from statistics import median
from tempfile import TemporaryDirectory

from bench import HERE, build, digest, require
from baseline_compare.run import boot

VERSIONS = {
    "before": "e841c4da0854b19acc23e07c4ff2af32af2b1867",
    "volume": "229610e71910ffbc9afa3ad543cf4b95f38b4fc2",
    "compact": "ab443e78f17572585e65e485bc237f0fa233c876",
}
CASES = ("ext2", "fat32")
COUNT = 256


def schedule():
    for rnd, order in enumerate(permutations(VERSIONS), 1):
        for name in order:
            yield rnd, name, CASES if rnd % 2 else CASES[::-1]


def run(arch, out):
    out.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        kernels = {name: build(work, out, arch, name, rev, depth=True, program=HERE / "mount.c")
                   for name, rev in VERSIONS.items()}
        image = work / "before/src/fs.img"
        hashes = {name: digest(kernel) for name, kernel in kernels.items()}
        hashes.update(image=digest(image), program=digest(work / "before/src/user/_lookup"))
        (out / "identity.json").write_text(json.dumps(dict(arch=arch, versions=VERSIONS,
                                                   hashes=hashes, cpus=3, count=COUNT), indent=2))
        for rnd, name, cases in schedule():
            log, disk = out / f"{rnd}-{name}.log", work / "run.img"
            shutil.copyfile(image, disk)
            require(digest(disk) == hashes["image"], log)
            with boot(arch, kernels[name], disk, log, True, hashes["image"]) as g:
                g.shell("mkdir /vp")
                for case in cases:
                    require(b" PASS\n" in g.shell("lookup " + case), log)
            print(arch, rnd, name, "recorded", flush=True)


def audit(arch, out):
    meta = json.loads((out / "identity.json").read_text())
    hashes = meta["hashes"]
    require(meta == dict(arch=arch, versions=VERSIONS, cpus=3, count=COUNT, hashes=hashes)
            and set(hashes) == {*VERSIONS, "image", "program"}
            and all(re.fullmatch("[0-9a-f]{64}", s) for s in hashes.values())
            and len(set(hashes.values())) == len(hashes), "identity")
    for log in out.glob("*.boot-timeout-*.log"):
        s = log.read_text()
        require(arch == "loongarch" and "hart " in s and "init:" not in s and "lookup " not in s, log)
    samples = {}
    for rnd, name, cases in schedule():
        log = out / f"{rnd}-{name}.log"
        s = log.read_text()
        require(s.startswith(f"qemu-system-{arch}64 ") and " -smp 3 " in s and
                f"/{name}/src/kernel/kernel-depth " in s and "cache=directsync" in s and
                "init: required svcfs ready" in s and "$ mkdir /vp\n" in s and
                not re.search("FAIL|panic:|kerneltrap", s), log)
        rows = re.findall(r"\$ lookup (\w+)\n([0-9a-f]+)\nmount timing (\d+) (\d+) PASS\n", s)
        require(tuple(row[0] for row in rows) == cases and s.count("lookup ") == len(cases), log)
        for case, raw, dev, n in rows:
            require((int(dev), int(n), len(raw)) == (CASES.index(case) + 2, COUNT, COUNT * 16), log)
            for k, op in enumerate(("mount", "umount")):
                values = sorted(int(raw[i:i+8], 16) for i in range(k * 8, len(raw), 16))
                require(len(values) == COUNT and values[0] > 0, log)
                for p in (50, 99):
                    samples[case, op, p, name, rnd] = values[(COUNT * p - 1) // 100]
    for case in CASES:
        for op in ("mount", "umount"):
            for p in (50, 99):
                vals = {v: [samples[case, op, p, v, r] for r in range(1, 7)] for v in VERSIONS}
                delta = [100 * (x / y - 1) for x, y in zip(vals["compact"], vals["before"])]
                print(arch, case, op, "p" + str(p), *(median(v) for v in vals.values()),
                      f"{median(delta):+.2f}%", sum(x > 0 for x in delta), "slower / 6")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("out", type=Path)
    args.add_argument("--run", action="store_true")
    opt = args.parse_args()
    for isa in ("riscv", "loongarch"):
        path = opt.out.resolve() / isa
        if opt.run:
            run(isa, path)
        audit(isa, path)
