"""Verify the four-way comparison and the separate 12-round tail samples."""
import csv
from itertools import chain
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys

from run import BASE, HERE, require

PAIR = ("previous", "candidate")


def tail(folder, settings):
    meta = json.loads((folder / "build.json").read_text())
    for key in ("arch", "base", "current", "previous_pair", "candidate", "cpus"):
        require(meta[key] == settings[key], (folder, key))
    with (folder / "tail.csv").open() as f:
        rows = list(csv.DictReader(f))
    order = [(i, k) for i in range(1, 13) for k in (PAIR if i % 2 else PAIR[::-1])]
    pools = {k: [] for k in PAIR}
    p99 = {k: [] for k in PAIR}
    for row, (i, name) in zip(rows, order, strict=True):
        log = folder / f"tail-{i}-{name}.log"
        require((int(row["round"]), row["name"], row["log"]) == (i, name, log.name), log)
        size = 7168 if name == "previous" else 6656
        require((int(row["wr_operations"]), int(row["wr_bytes"])) == (1536, 256 * size), log)
        text = log.read_text()
        require("pairbench write 4 1\nREADY\n" in text and "verified\n$ " in text and
                "pairbench check 4 1\nchecked\n$ " in log.with_suffix(".reboot.log").read_text(), log)
        sample, = re.findall(r"ticks((?: \d+)+)\n", text)
        ticks = sorted(map(int, sample.split()))
        require(len(ticks) == 256 and ticks[0] > 0 and
                (ticks[243], ticks[253]) == (int(row["p95"]), int(row["p99"])), log)
        pools[name].extend(ticks)
        p99[name].append(ticks[253])
    for name in PAIR:
        ordered = sorted(pools[name])
        yield [meta["arch"], name, len(ordered), median(p99[name]),
               ordered[(len(ordered)*99-1)//100], min(p99[name]), max(p99[name])]


def check(root):
    reference = None
    paired = []
    for arch in ("riscv", "loongarch"):
        folder = root / arch
        meta = json.loads((folder / "build.json").read_text())
        require(meta["arch"] == arch and meta["base"] == BASE, folder)
        key = meta["cpus"], meta["candidate"]
        if reference is None:
            reference = key
        require(key == reference, "different host CPUs or source revisions")
        summary = subprocess.check_output([sys.executable, HERE / "analyze_redo.py", folder, "--matched"])
        require(summary == (folder / "summary.csv").read_bytes(), folder)
        paired.append(tail(root / f"tail-{arch}", meta))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("arch kernel samples p99_median p99_pooled p99_min p99_max".split())
    writer.writerows(chain.from_iterable(paired))


if __name__ == "__main__":
    check(Path(sys.argv[1]))
