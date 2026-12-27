"""Recheck the guest, offline contents and QMP deltas before producing a summary."""
import csv
from itertools import permutations
import json
from pathlib import Path
from statistics import median
import sys

from growth import BEFORE_APPEND, BEFORE_REDO, CASES, SIZE, inspect
from run import BASE, BEFORE_CACHE, BEFORE_MEMORY, BEFORE_SLOTS, LOOKUP, require

NAMES = ("buaa", "team", "candidate")


def read_trial(path, rnd, name):
    inspect(path, rnd)
    order = CASES[rnd-1:] + CASES[:rnd-1]
    rows = json.loads((path / "counters.json").read_text())
    require([(r["dev"], r["chunk"]) for r in rows] == order, path)
    for file, op in (("live.log", "run"), ("reboot.log", "check")):
        text = (path / file).read_text()
        require("-smp 3 " in text and "cache=directsync" in text and
                ("init: required svcfs ready" in text) == (name != "buaa") and
                not any(s in text for s in ("FAIL", "panic:", "kerneltrap")), path)
        commands = text.split("$ growth ")[1:]
        require(len(commands) == len(order), path)
        for segment, (dev, chunk) in zip(commands, order):
            args = f"{op} {dev} {rnd} {chunk}"
            require(segment.startswith(args + "\n") and segment.count(f"growth {args} PASS\n") == 1, path)
            if op == "run":
                require("READY\n\n+\n!\n" in segment, path)
    for r in rows:
        start, create, done = [r[k] for k in ("before", "create", "write_close")]
        require(r["create_ns"] > 0 and r["write_close_ns"] > 0 and
                start.keys() == create.keys() == done.keys() and
                all(0 <= start[k] <= create[k] <= done[k] for k in start), path)
        writes = done["wr_operations"] - create["wr_operations"]
        size = done["wr_bytes"] - create["wr_bytes"]
        require(writes > 0 and size >= SIZE, path)
        yield (r["dev"], r["chunk"]), dict(
            create_us=r["create_ns"]/1000, create_writes=create["wr_operations"]-start["wr_operations"],
            write_close_ms=r["write_close_ns"]/1e6, mib_s=(SIZE/1048576)*1e9/r["write_close_ns"],
            write_ops=writes, write_ops_per_KiB=writes/(SIZE/1024), write_amplification=size/SIZE,
            read_ops=done["rd_operations"] - create["rd_operations"])


def summary(folder):
    for arch in ("riscv", "loongarch"):
        d = folder / arch
        config = json.loads((d / "build.json").read_text())
        require((config["arch"], config["base"]) == (arch, BASE), d)
        if arch == "riscv":
            candidate, control, cpus = config["candidate"], config["current"], config["cpus"]
            require(control in (LOOKUP, BEFORE_REDO, BEFORE_APPEND, BEFORE_MEMORY, BEFORE_SLOTS, BEFORE_CACHE) and candidate not in (None, control, BASE), d)
        require((config["candidate"], config["current"], config["cpus"]) == (candidate, control, cpus), d)
        data = {(case, name): [] for case in CASES for name in NAMES}
        for rnd, order in enumerate(permutations(NAMES), 1):
            for name in order:
                for case, row in read_trial(d / f"{rnd}-{name}", rnd, name):
                    data[case, name].append(row)
        for case in CASES:
            for name in NAMES:
                batch = data[case, name]
                require(len(batch) == 6, case)
                dev, chunk = case
                row = dict(arch=arch, backend=("xv6", "ext2", "fat32")[dev-1], chunk=chunk,
                           variant=name, calls=SIZE//chunk)
                row.update({k: median(r[k] for r in batch) for k in batch[0]})
                for ref in NAMES[:2]:
                    changes = [100*(r["mib_s"]/b["mib_s"]-1)
                               for r, b in zip(batch, data[case, ref])]
                    row[f"paired_vs_{ref}_pct"] = median(changes)
                    row[f"wins_vs_{ref}"] = sum(c > 0 for c in changes)
                    row[f"worst_vs_{ref}_pct"] = min(changes)
                yield {k: round(v, 5) if isinstance(v, float) else v for k, v in row.items()}


if __name__ == "__main__":
    rows = list(summary(Path(sys.argv[1])))
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
