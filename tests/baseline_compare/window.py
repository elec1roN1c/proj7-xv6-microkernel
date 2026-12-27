"""Vary a sequential working set around the 16 KiB svcfs data budget."""
import argparse
import csv
from itertools import permutations
import json
from pathlib import Path
import re
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from run import BASE, BEFORE_CACHE, build, require, sample

SIZES = (8, 16, 17, 24, 32)
VERSIONS = ("buaa", "team", "candidate")


def orders():
    for rnd, order in enumerate(permutations(VERSIONS), 1):
        for name in order:
            yield rnd, name, SIZES if rnd % 2 else SIZES[::-1]


def run(arch, path, sha):
    path.mkdir(parents=True)
    with TemporaryDirectory() as tmp, (path / "samples.csv").open("w") as f:
        work = Path(tmp)
        kernels, img, disk = build(arch, work, path, sha, BEFORE_CACHE, window=True)
        writer = None
        for rnd, name, sizes in orders():
            log = path / f"{rnd}-{name}.log"
            rows = sample(arch, name, kernels[name], img, disk, work, log,
                          [("window", size, 1) for size in sizes], retry_harts=True)
            for row in rows:
                row.update(arch=arch, variant=name, image=disk, round=rnd, kib=row.pop("chunk"))
                if not writer:
                    writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
            f.flush()


def audit(arch, path, observed):
    meta = json.loads((path / "build.json").read_text())
    require(meta["arch"] == arch and meta["base"] == BASE and
            meta["current"] == BEFORE_CACHE and meta["candidate"] not in (BASE, BEFORE_CACHE)
            and re.fullmatch("[0-9a-f]{40}", meta["candidate"]), arch)
    require(set(meta["hashes"]) == {*VERSIONS, "image", "binary"} and
            all(re.fullmatch("[0-9a-f]{64}", h) for h in meta["hashes"].values()), arch)
    require("pairbench seed\nseeded\n$ " in (path / "seed.log").read_text(), "seed")
    for log in path.glob("*.boot-timeout-*.log"):
        s = log.read_text()
        require(arch == "loongarch" and "hart " in s and "init:" not in s and "READY" not in s, log)
    with (path / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 90, arch)
    samples = {}
    pos = 0
    for rnd, name, sizes in orders():
        log = path / f"{rnd}-{name}.log"
        s = log.read_text()
        require(s.startswith(f"qemu-system-{arch}64 ") and " -smp 3 " in s and
                f"/{name}/src/kernel/kernel " in s and "cache=directsync" in s and
                ("init: required svcfs ready" in s) == (name != "buaa") and
                not re.search("FAIL|panic:|kerneltrap", s), log)
        require(re.findall(r"pairbench window (\d+) 1\nREADY\n", s) == list(map(str, sizes))
                and s.count("!") == 5 and re.findall(r"window (\d+) reads (\d+)\nverified\n", s)
                == [(str(k), str(k * 32)) for k in sizes], log)
        for k in sizes:
            row = rows[pos]
            pos += 1
            require((row["arch"], row["variant"], int(row["round"]), int(row["kib"]),
                     row["image"], row["mode"], row["clients"], int(row["calls"])) ==
                    (arch, name, rnd, k, meta["hashes"]["image"], "window", "1", k * 32), row)
            reads, elapsed = int(row["rd_operations"]), int(row["host_ns"])
            require(reads >= 0 and int(row["rd_bytes"]) == reads * 1024 and
                    all(int(row[key]) == 0 for key in ("wr_bytes", "wr_operations", "flush_operations"))
                    and elapsed > 0, row)
            observed.append(f"{log.name} window {k} 1 {elapsed // 1000} {reads} 0")
            samples[name, k, rnd] = (k * 32 * 10**9 / (1024 * elapsed), reads)
    for k in SIZES:
        rates = {v: [samples[v, k, i][0] for i in range(1, 7)] for v in VERSIONS}
        io = [median(samples[v, k, i][1] for i in range(1, 7)) for v in VERSIONS]
        def paired(v):
            changes = [100*(a/b-1) for a, b in zip(rates["candidate"], rates[v])]
            return f"{median(changes):+.2f}% ({sum(x > 0 for x in changes)}/6)"
        print(arch, k, "MiB/s", *(f"{median(rates[v]):.3f}" for v in VERSIONS),
              "reads", *io, "vs BUAA", paired("buaa"), "vs team", paired("team"))
    return meta["candidate"], tuple(meta["cpus"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", metavar="REV")
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.build + "^{commit}"], text=True).strip() if args.build else None
    pins = set()
    observed = []
    for arch in ("riscv", "loongarch"):
        root = args.out.resolve() / arch
        if sha:
            run(arch, root, sha)
        pins.add(audit(arch, root, observed))
    if not sha:
        log = (args.out / "run.log").read_text().splitlines()
        require([line for line in log if ".log window " in line] == observed, "run log")
        require(log[-1] == "EXIT:0", "incomplete run")
    require(len(pins) == 1, "revision or CPU set changed")
