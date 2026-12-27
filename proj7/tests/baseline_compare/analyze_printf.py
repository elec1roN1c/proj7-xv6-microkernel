"""Check paired printf serial transcripts, then compute medians and ranges."""
import argparse
import csv
from itertools import permutations
import json
from statistics import median
import sys
from pathlib import Path

from console import PAYLOAD
from printf_compare import OLD, NEW, PROGRAMS, SIZES
from run import require


def summarize(folder, arch):
    config = json.loads((folder / "build.json").read_text())
    require((config["arch"], config["old"], config["new"]) == (arch, OLD, NEW), config)
    with (folder / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == 36, folder)
    data = {(name, size): [] for name in PROGRAMS for size in SIZES}
    for rnd, sizes in enumerate(permutations(SIZES), 1):
        order = PROGRAMS if rnd % 2 else PROGRAMS[::-1]
        for slot, name in enumerate(order, 1):
            log = folder / f"{rnd}-{name}.log"
            serial = log.read_bytes()
            require(b"init: required svcfs ready" in serial and b"panic:" not in serial
                    and b"kerneltrap" not in serial, log)
            expected = bytearray()
            for size in sizes:
                row = rows.pop(0)
                require((int(row["round"]), int(row["slot"]), row["program"],
                         int(row["bytes_per_printf"])) == (rnd, slot, name, size), row)
                ns, ticks = int(row["host_ns"]), int(row["guest_ticks"])
                require(ns > 0 and ticks >= 0, row)
                expected += f"{name} {size}\nREADY\n\n".encode() + PAYLOAD
                expected += f"\nticks {ticks}\n$ ".encode()
                data[name, size].append(ns)
            if name == "fmtnew":
                expected += b"fmtnew test\ninput> ok\nredirect PASS\n$ "
            require(serial.partition(b"\n$ ")[2] == expected, log)

    for size in SIZES:
        old, new = (data[name, size] for name in PROGRAMS)
        yield dict(arch=arch, bytes_per_printf=size, calls=len(PAYLOAD)//size,
                   old_ms=median(old)/1e6, new_ms=median(new)/1e6,
                   saved_pct=100*(1-median(new)/median(old)),
                   old_min_ms=min(old)/1e6, old_max_ms=max(old)/1e6,
                   new_min_ms=min(new)/1e6, new_max_ms=max(new)/1e6,
                   faster_rounds=sum(b < a for a, b in zip(old, new)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    results = [row for arch in ("riscv", "loongarch") for row in summarize(folder / arch, arch)]
    writer = csv.DictWriter(sys.stdout, fieldnames=results[0], lineterminator="\n")
    writer.writeheader()
    for row in results:
        writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})
