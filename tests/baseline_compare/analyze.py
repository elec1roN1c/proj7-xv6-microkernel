"""Check the paired data and emit rate/latency summaries from an evidence directory."""
import argparse
import csv
from itertools import permutations
import json
from pathlib import Path
from statistics import median
import struct
import sys

from run import BASE, BEFORE_ACK, BEFORE_GATE, BEFORE_LAYOUT, BEFORE_PAIR, CURRENT, HOT_READ, BEFORE_CACHE, BEFORE_MEMORY, BEFORE_SLOTS, LOOKUP, READS, WRITES, require


def load(folder, arch):
    config = json.loads((folder / "build.json").read_text())
    third = "candidate" if config.get("candidate") else "control"
    with (folder / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    layout = config["current"] == BEFORE_LAYOUT
    first = "unpaired" if layout else "buaa"
    require((config["arch"], config["base"]) == (arch, BEFORE_PAIR if layout else BASE), config)
    require(config["current"] == CURRENT or
            (third == "candidate" and config["current"] in (HOT_READ, BEFORE_PAIR, BEFORE_LAYOUT, BEFORE_ACK, BEFORE_GATE, LOOKUP, BEFORE_MEMORY, BEFORE_SLOTS, BEFORE_CACHE)), config)
    groups = {c: {} for c in READS + WRITES}
    for row in rows:
        mode, chunk, clients = row["mode"], int(row["chunk"]), int(row["clients"])
        key = (mode, chunk, clients)
        rnd, name, slot = int(row["round"]), row["variant"], int(row["slot"])
        group = groups[key]
        require((rnd, name) not in group and row["image"] == config["hashes"]["image"]
                and arch == row["arch"] and slot in (1, 2, 3), row)
        calls = int(row["calls"])
        expected = {"cold": 128, "hot": 2097152//chunk, "write": 256 if chunk == 4 else 64}
        require(calls == expected[mode] and int(row["host_ns"]) > 0, row)
        if mode == "write":
            raw = bytes.fromhex(row["receipt"])
            if name in ("team", "candidate", "unpaired"):
                magic, state, req, ino, off, n, result = struct.unpack("<IIQIIIi", raw)
                count = calls//clients
                require((magic, state, req & 0xffffffff, off, n, result) ==
                        (0x31525746, 2, count, (count-1)*chunk, chunk, chunk)
                        and req >> 32 and ino > 1, row)
                if config["current"] in (BEFORE_ACK, BEFORE_GATE):
                    old_ack = config["current"] == BEFORE_ACK and name == "team"
                    writes, kib = (9, 10) if old_ack else (6, 7)
                    require(int(row["wr_operations"]) == calls * writes and
                            int(row["wr_bytes"]) == calls * kib * 1024, row)
                elif layout or (config["current"] == BEFORE_PAIR and chunk == 4):
                    writes = 10 if name == ("unpaired" if layout else "team") else 9
                    require(int(row["wr_operations"]) == calls * writes and
                            int(row["wr_bytes"]) == calls * 10 * 1024, row)
            else:
                require(raw == bytes(32), row)
            require(int(row["wr_bytes"]) >= calls*chunk, row)
        else:
            require(not row["receipt"] and int(row["wr_operations"]) == 0, row)
            size = int(row["rd_bytes"])
            require(size == 0 if mode == "hot" else size >= 128*1024, row)
        group[rnd, name] = row

    for key, group in groups.items():
        orders = []
        for rnd in range(1, 7):
            order = sorted((int(r["slot"]), n) for (i, n), r in group.items() if i == rnd)
            require([slot for slot, _ in order] == [1, 2, 3], key)
            orders.append(tuple(n for _, n in order))
        require(len(group) == 18 and set(orders) == set(permutations((first, "team", third))), key)
    return groups, (config["current"], config.get("candidate"))


def summary(folder):
    for arch in ("riscv", "loongarch"):
        groups, versions = load(folder / arch, arch)
        if arch == "riscv":
            expected = versions
        require(versions == expected, "versions differ between architectures")
        current, candidate = versions
        first = "unpaired" if current == BEFORE_LAYOUT else "buaa"
        for (mode, chunk, clients), group in groups.items():
            for name in (first, "team", "candidate" if candidate else "control"):
                rows = [group[i, name] for i in range(1, 7)]
                calls = int(rows[0]["calls"])
                unit = "MiB/s" if mode != "write" else "writes/s"
                size = calls*chunk/1048576 if mode != "write" else calls
                times = [int(r["host_ns"]) for r in rows]
                rates = [size*1e9/t for t in times]
                base = [int(group[i, first]["host_ns"]) for i in range(1, 7)]
                io = "wr_operations" if mode == "write" else "rd_operations"
                row = dict(arch=arch, mode=mode, chunk=chunk, clients=clients, variant=name,
                           unit=unit, median_rate=median(rates), min_rate=min(rates),
                           max_rate=max(rates), median_ms=median(times)/1e6,
                           us_per_call=median(times)/calls/1000,
                           rate_change_pct=100*(median(rates)/median(size*1e9/t for t in base)-1),
                           slower_pairs=sum(t > b for t, b in zip(times, base)),
                           median_device_ops=median(int(r[io]) for r in rows))
                if candidate:
                    team = [int(group[i, "team"]["host_ns"]) for i in range(1, 7)]
                    row["vs_team_pct"] = 100*(median(rates)/median(size*1e9/t for t in team)-1)
                    row["wins_vs_team"] = sum(t < b for t, b in zip(times, team))
                    row["min_pair_vs_team_pct"] = min(100*(b/t-1) for t, b in zip(times, team))
                if current in (LOOKUP, BEFORE_MEMORY, BEFORE_SLOTS, BEFORE_CACHE):
                    # The median of the six ratios can differ from the ratio
                    # of the two median rates. Keep both statistics explicit.
                    row["paired_vs_buaa_pct"] = median(100*(b/t-1) for t, b in zip(times, base))
                    row["paired_vs_team_pct"] = median(100*(b/t-1) for t, b in zip(times, team))
                yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    results = list(summary(parser.parse_args().folder))
    writer = csv.DictWriter(sys.stdout, fieldnames=results[0], lineterminator="\n")
    writer.writeheader()
    for row in results:
        writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})
