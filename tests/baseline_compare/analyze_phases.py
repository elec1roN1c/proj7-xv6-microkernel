"""Recheck WRITE/ACK timings and optional nested ACK intervals."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median
import struct
import sys

from run import BEFORE_ACK, BEFORE_GATE, BEFORE_PAIR, require


def summarize(root, arch):
    plain = json.loads((root / "fs" / arch / "build.json").read_text())
    detail = plain["current"] in (BEFORE_ACK, BEFORE_GATE)
    require(plain["current"] in (BEFORE_PAIR, BEFORE_ACK, BEFORE_GATE) and
            plain["candidate"] != plain["current"], plain)
    if plain["current"] == BEFORE_GATE:
        stages = (("old", BEFORE_GATE, 6, 7), ("new", plain["candidate"], 6, 7))
    elif detail:
        stages = (("old", BEFORE_ACK, 9, 10), ("new", plain["candidate"], 6, 7))
    else:
        stages = (("base", BEFORE_PAIR, 10, 10), ("paired", plain["candidate"], 9, 10))
    for stage, version, ops, kib in stages:
        folder = root / stage / arch
        config = json.loads((folder / "build.json").read_text())
        require(config["arch"] == arch and config["candidate"] == version, config)
        if detail:
            require(config["current"] == version and config["cpus"] == plain["cpus"] and
                    config["base"] == plain["base"], config)
        with (folder / "phases.csv").open() as f:
            rows = list(csv.DictReader(f))
        require(len(rows) == 6, folder)
        for clients in (1, 2):
            group = [r for r in rows if int(r["clients"]) == clients]
            require([int(r["round"]) for r in group] == [1, 2, 3], folder)
            for row in group:
                n = 256 // clients
                magic, state, req, ino, off, size, rc = struct.unpack(
                    "<IIQIIIi", bytes.fromhex(row["receipt"]))
                require((magic, state, req & 0xffffffff, off, size, rc) ==
                        (0x31525746, 2, n, 4*(n-1), 4, 4) and req >> 32 and ino > 1, row)
                require(row["arch"] == arch and int(row["wr_operations"]) == ops*256
                        and int(row["wr_bytes"]) == kib*256*1024, row)
                wait, held, write, ack, other = (int(row[k]) for k in
                                                ("wait", "held", "write", "ack", "other"))
                require(min(wait, write, ack, other) > 0 and write + ack + other == held, row)
                stem = f"{row['round']}-{clients}"
                log = (folder / f"{stem}.log").read_bytes()
                reboot = (folder / f"{stem}.reboot.log").read_bytes()
                marker = f"phases {wait} {held} {write} {ack}"
                if detail:
                    rpc, resolve, io, writes = (int(row[k]) for k in ("rpc", "resolve", "io", "ack_writes"))
                    require(held - write > rpc > resolve > ack > io > 0 and writes == (ops-5)*256, row)
                    marker += f" {rpc} {resolve} {io} {writes}"
                require(log.count(b"phases ") == 1 and log.endswith(
                    f"pairbench write 4 {clients}\nREADY\n\n{marker}\n!\n verified\n$ ".encode()), row)
                require(reboot.endswith(f"pairbench check 4 {clients}\nchecked\n$ ".encode()), row)
            record = dict(arch=arch, stage=stage, clients=clients)
            keys = ["wait", "held", "write", "ack", "other"]
            if detail:
                keys += ["rpc", "resolve", "io"]
                record["io_pct_rpc"] = round(median(100*int(r["io"])/int(r["rpc"]) for r in group), 2)
                record["rpc_outside_resolve_ticks_per_call"] = round(median(
                    (int(r["rpc"]) - int(r["resolve"]))/256 for r in group), 2)
            for key in keys:
                record[key + "_ticks_per_call"] = round(median(int(r[key])/256 for r in group), 2)
                if key != "held":
                    record[key + "_pct_held"] = round(median(
                        100*int(r[key])/int(r["held"]) for r in group), 2)
            yield record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    rows = [r for arch in ("riscv", "loongarch") for r in summarize(root, arch)]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
