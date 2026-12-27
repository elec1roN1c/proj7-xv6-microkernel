"""Check the balanced redo experiment and summarize throughput and latency."""
import argparse
from collections import Counter
import csv
from itertools import groupby, pairwise
import json
from pathlib import Path
import re
from statistics import median
import struct
import sys

from run import BASE, require
from run_pair import FULL_ACK, PREVIOUS_PAIR, SERIAL

NAMES = ("buaa", "team", "previous", "candidate")


def check_order(rows, sector_ack=False):
    groups = [(key, [r["name"] for r in group]) for key, group in
              groupby(rows, lambda r: (r["phase"], int(r["round"]), int(r["clients"])))]
    keys = [(phase, i, c) for phase in ("speed", "latency") for i in range(1, 9)
            for c in ((1, 2) if i % 2 else (2, 1))]
    require([key for key, _ in groups] == keys, "incomplete rounds")
    for phase in ("speed", "latency"):
        for clients in (1, 2):
            orders = [order for (p, _, c), order in groups if (p, c) == (phase, clients)]
            if sector_ack:
                pair = ["previous", "candidate"]
                require(orders == [pair, pair[::-1], pair[::-1], pair]*2, orders)
                continue
            require(all(Counter(seq) == Counter(NAMES) for seq in orders), orders)
            require(all(Counter(col) == Counter(NAMES*2) for col in zip(*orders)), orders)
            pairs = Counter(edge for order in orders for edge in pairwise(order))
            require(len(pairs) == 12 and set(pairs.values()) == {2}, pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sector-ack", action="store_true")
    mode.add_argument("--matched", action="store_true")
    args = parser.parse_args()
    folder = args.folder
    meta = json.loads((folder / "build.json").read_text())
    sector = args.matched or args.sector_ack
    team = meta["candidate"] if args.matched else SERIAL
    previous = team if args.matched else FULL_ACK if sector else PREVIOUS_PAIR
    require((meta["base"], meta["current"], meta["previous_pair"]) == (BASE, team, previous), meta)
    if args.matched:
        for name in NAMES:
            for suffix in ("build.log", "latency.build.log"):
                cmd = (folder / f"{name}.{suffix}").read_text()
                for flag in ("DUAL_RECEIPTS", "PAIR_WRITES", "SECTOR_ACK"):
                    enabled = name == "candidate" or (name == "previous" and flag != "SECTOR_ACK")
                    require((f"-DPROJ7_{flag}" in cmd) == enabled, (name, flag, suffix))
    with (folder / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    check_order(rows, args.sector_ack)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("arch clients kernel ops p95 p99 pooled_p99 p99_min p99_max "
                    "speed_pairs latency_pairs wr_ops wr_KiB write_ms".split())
    for clients in ("1", "2"):
        for name in NAMES[2:] if args.sector_ack else NAMES:
            batch = [r for r in rows if r["clients"] == clients and r["name"] == name]
            speed, timed = batch[:8], batch[8:]
            ticks = []
            for r in batch:
                log = folder / r["log"]
                require(log.name == f"{r['phase']}-{r['round']}-{clients}-{name}.log", log)
                text = log.read_text()
                require("verified\n$ " in text and "checked\n$ " in
                        log.with_suffix(".reboot.log").read_text(), log)
                require((r["mode"], r["chunk"], r["calls"]) == ("write", "4", "256"), r)
                pairs = int(r["pairs"])
                if name != "buaa":
                    cap = 128 if clients == "2" and name in ("previous", "candidate") else 0
                    saving = 4 if sector or name == "candidate" else 2
                    solo_kib = 1664 if sector and name == "candidate" else 1792
                    require(0 <= pairs <= cap and int(r["wr_operations"]) == 1536-saving*pairs
                            and int(r["wr_bytes"]) == (solo_kib-4*pairs)*1024, log)
                if args.matched:
                    for i, field in enumerate(("receipt", "second")):
                        raw = bytes.fromhex(r[field])
                        if name == "buaa" or (i and not pairs):
                            require(raw == bytes(32), log)
                            continue
                        magic, state, req, ino, off, n, size = struct.unpack("<IIQIIIi", raw)
                        pos = req & 0xffffffff
                        limit = 256 // int(clients)
                        require(req >> 32 and ino > 1 and (magic, state, off, n, size) ==
                                (0x31525746, 2, (pos-1)*4, 4, 4), log)
                        require(pairs <= pos <= limit if i else pos == limit, log)
                if r["phase"] == "speed":
                    require(float(r["ops"]) == round(256e9/int(r["host_ns"]), 2), log)
                else:
                    line, = re.findall(r"ticks((?: \d+)+)\n", text)
                    values = sorted(map(int, line.split()))
                    require(len(values) == 256 and values[0] > 0 and
                            (values[243], values[253]) == (int(r["p95"]), int(r["p99"])), log)
                    ticks.extend(values)
            p99 = [int(r["p99"]) for r in timed]
            writer.writerow([meta["arch"], clients, name,
                             round(median(float(r["ops"]) for r in speed), 3),
                             median(int(r["p95"]) for r in timed), median(p99),
                             sorted(ticks)[(len(ticks)*99-1)//100], min(p99), max(p99),
                             sum(int(r["pairs"]) for r in speed),
                             sum(int(r["pairs"]) for r in timed),
                             median(int(r["wr_operations"]) for r in speed),
                             median(int(r["wr_bytes"]) for r in speed)/1024,
                             round(median(int(r["wr_total_time_ns"]) for r in speed)/1e6, 3)])


if __name__ == "__main__":
    main()
