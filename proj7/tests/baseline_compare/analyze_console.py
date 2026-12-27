"""Validate the UART experiment against raw serial logs and summarize six rounds."""
import argparse
import csv
from itertools import permutations
import json
from pathlib import Path
from statistics import median
import sys

from console import PAYLOAD, VERSIONS
from run import require


def summarize(folder, arch):
    config = json.loads((folder / "build.json").read_text())
    require(config["arch"] == arch and config["versions"] == VERSIONS, config)
    with (folder / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 54, arch)
    data = {}
    orders = list(permutations((1, 32, 256)))
    for rnd, order in enumerate(permutations(VERSIONS), 1):
        for slot, name in enumerate(order, 1):
            log = f"{rnd}-{name}.log"
            serial = (folder / log).read_bytes()
            require(serial.count(PAYLOAD) == 3 and b"panic:" not in serial, log)
            for chunk in orders[rnd-1]:
                row = rows.pop(0)
                require((row["arch"], int(row["round"]), int(row["slot"]), row["variant"],
                         row["image"], row["log"], int(row["chunk"])) ==
                        (arch, rnd, slot, name, config["hashes"]["image"], log, chunk), row)
                ns, ticks = int(row["host_ns"]), int(row["guest_ticks"])
                require(int(row["bytes"]) == int(row["calls"])*chunk == len(PAYLOAD)
                        and ns > 0 and ticks >= 0, row)
                pattern = f"uartbench {chunk}\nREADY\n\n".encode() + PAYLOAD
                pattern += f"\nticks {ticks}\n$ ".encode()
                require(serial.count(pattern) == 1, log)
                data[rnd, name, chunk] = ns, ticks

    for chunk in orders[0]:
        queued = [data[i, "queued", chunk][0] for i in range(1, 7)]
        for name in VERSIONS:
            times, ticks = zip(*(data[i, name, chunk] for i in range(1, 7)))
            yield dict(arch=arch, chunk=chunk, variant=name, calls=len(PAYLOAD)//chunk,
                       median_ms=median(times)/1e6, min_ms=min(times)/1e6, max_ms=max(times)/1e6,
                       elapsed_vs_queued_pct=100*(median(times)/median(queued)-1),
                       slower_than_queued=sum(t > q for t, q in zip(times, queued)),
                       median_ticks=median(ticks), min_ticks=min(ticks), max_ticks=max(ticks))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    results = [row for arch in ("riscv", "loongarch") for row in summarize(folder / arch, arch)]
    writer = csv.DictWriter(sys.stdout, fieldnames=results[0], lineterminator="\n")
    writer.writeheader()
    for row in results:
        writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})
