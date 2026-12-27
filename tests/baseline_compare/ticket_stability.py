"""Check time drift within four-round blocks of the verified ticket comparisons."""
import argparse
import json
import lzma
from pathlib import Path
from statistics import median

from ack_queue import ROOT_BYTES, queue_stats, require, ticks
from release.footprint import load_digest, loads
from stream_write.audit import root_file
from verify_ack_queue import write


def application(folder):
    with lzma.open(folder / "seed.img.xz") as seed:
        return load_digest(loads(root_file(seed.read(ROOT_BYTES), "pairbench")[1]))


def blocks(folder, arch, series, cost):
    rows = {}
    for line in (folder / "raw.jsonl").read_text().splitlines():
        row = json.loads(line)
        key = row["phase"], row["clients"], row["name"], row["mode"], row["round"]
        require(key not in rows and 1 <= row["round"] <= 24 and row["calls"] == 256, key)
        if row["phase"] == "latency":
            value = ticks(folder / row["log"])[253]
        elif row["phase"] == "queue":
            value = queue_stats(folder / row["log"])["waiting"] / 256
        else:
            value = 256e9 / row["host_ns"]
        rows[key] = value, row["wr_total_time_ns"] / row["wr_operations"] / 1000
    require(len(rows) == (192 if cost else 576), folder)

    metrics = {"speed": "ops", "latency": "batch_p99", "queue": "waiting"}
    for phase in (["speed"] if cost else metrics):
        for clients in (1, 2):
            for name, old in (("fused", "oldwide"), ("narrow", "oldnarrow")):
                ref = (name if cost else old, "write")
                new = (name, "ticket" if cost else "write")
                for start in range(1, 25, 4):
                    group = range(start, start+4)
                    a, b = [[rows[phase, clients, *kind, i] for i in group] for kind in (ref, new)]
                    changes = [100*(y[0]/x[0]-1) for x, y in zip(a, b, strict=True)]
                    yield dict(series=series, arch=arch, phase="cost" if cost else phase, clients=clients, width=name,
                               metric=metrics[phase], first_round=start, last_round=start+3,
                               reference=median(t[0] for t in a), candidate=median(t[0] for t in b),
                               paired_pct=median(changes), reference_write_us=median(t[1] for t in a),
                               candidate_write_us=median(t[1] for t in b))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("performance", type=Path)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    first = args.performance
    repeat = first / "repeat"
    require((first / "version").read_bytes() == (repeat / "version").read_bytes(), "version")
    results = []
    for arch in ("loongarch", "riscv"):
        a, b = [root / "bench" / arch for root in (first, repeat)]
        ma, mb = [json.loads((p / "manifest.json").read_text()) for p in (a, b)]
        for field in ("arch", "candidate", "variants", "trees", "loaded", "cpus", "qemu", "disk_bytes"):
            require(ma[field] == mb[field], (arch, field))
        for kind in ("bench", "cost"):
            a, b = [root / kind / arch for root in (first, repeat)]
            require(application(a) == application(b), (arch, kind, "different application"))
            results.extend(blocks(a, arch, "first", kind == "cost"))
            results.extend(blocks(b, arch, "repeat", kind == "cost"))
    require(len(results) == 384, "complete time blocks")
    write(args.csv, results)
