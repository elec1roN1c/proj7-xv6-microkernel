"""Check the raw logs against the per-batch CSV and print paired comparisons."""
import csv
from itertools import permutations
import json
from pathlib import Path
import re
from statistics import median
import sys

from depth import CASES, COUNT, require


def replay(folder):
    identity = json.loads((folder / "identity.json").read_text())
    versions = ("before", "inline", "cache")
    count = identity["count"]
    require(count in (256, COUNT) and identity["cpus"] == 3 and
            len(set(identity["versions"].values())) == 3, identity)
    with (folder / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    require(len(rows) == len(CASES)*18, folder)
    data = {(case, v): [] for case in CASES for v in versions}
    it = iter(rows)
    for i, order in enumerate(permutations(versions)):
        for v in order:
            log = folder / f"{i}-{v}.log"
            text = log.read_text()
            batches = text.split("$ lookup ")[1:]
            require("-smp 3 " in text and "FAIL" not in text and len(batches) == len(CASES), log)
            cases = list(CASES)
            for case, batch in zip(cases[2*i:] + cases[:2*i], batches):
                path, byte = CASES[case]
                require(batch.startswith(f"{path} {byte} {case[2]}\nREADY\n\n!\n") and
                        "\nverified\n" in batch, log)
                if case[2] == 2:
                    a, b, c, d = map(int, batch.splitlines()[4].split()[1:])
                    require(all(0 < (end-start) % 2**32 < 2**31
                                for start in (a, c) for end in (b, d)), log)
                raw, = re.findall(r"(?m)^[a-f0-9]+$", batch)
                require(len(raw) == count * 8, log)
                ticks = sorted(int(raw[j:j+8], 16) for j in range(0, len(raw), 8))
                r = next(it)
                require((int(r["round"]), r["version"], r["backend"], int(r["depth"]), int(r["clients"]))
                        == (i, v, *case), log)
                require(r["reads_before"] == r["reads_after"] and r["writes_before"] == r["writes_after"], log)
                ranks = [ticks[(p*count - 1)//100] for p in (50, 95, 99)]
                require(min(ticks) > 0 and ranks == [int(r[k]) for k in ("p50", "p95", "p99")], log)
                data[case, v].append((count * 1e9 / int(r["host_ns"]), *ranks))
    print(identity["arch"], len(rows), "batches", count*len(rows), "opens verified")
    for case in CASES:
        print(*case, end=" ")
        for v in versions:
            print(v, *[round(median(x), 1) for x in zip(*data[case, v])], end=" ")
        print()
    for v in versions[:2]:
        for clients in (1, 2):
            for depth in (1, 6):
                group = [c for c in CASES if c[1:] == (depth, clients)]
                print(v, "depth", depth, "clients", clients, end=" ")
                for j, metric in enumerate(("ops/s", "p50", "p95", "p99")):
                    ratios = [b[j] / a[j] for c in group for a, b in zip(data[c, v], data[c, "cache"])]
                    wins = sum(x > 1 if j == 0 else x < 1 for x in ratios)
                    print(f"{metric} {100*(median(ratios)-1):+.1f}% ({wins}/{len(ratios)})", end=" ")
                print()


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
