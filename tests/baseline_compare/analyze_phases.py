"""Recheck the timing probes and summarize mutually exclusive gate-held intervals."""
import argparse
import csv
import json
from pathlib import Path
from statistics import median
import struct
import sys

from run import BEFORE_PAIR, require


def summarize(root, arch):
    plain = json.loads((root / "fs" / arch / "build.json").read_text())
    require(plain["current"] == BEFORE_PAIR and plain["candidate"] != BEFORE_PAIR, plain)
    for stage, version, ops in (("base", BEFORE_PAIR, 10), ("paired", plain["candidate"], 9)):
        folder = root / stage / arch
        config = json.loads((folder / "build.json").read_text())
        require(config["arch"] == arch and config["candidate"] == version, config)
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
                        and int(row["wr_bytes"]) == 2560*1024, row)
                wait, held, write, ack, other = (int(row[k]) for k in
                                                ("wait", "held", "write", "ack", "other"))
                require(min(wait, write, ack, other) > 0 and write + ack + other == held, row)
                stem = f"{row['round']}-{clients}"
                log = (folder / f"{stem}.log").read_bytes()
                reboot = (folder / f"{stem}.reboot.log").read_bytes()
                marker = f"phases {wait} {held} {write} {ack}"
                require(log.count(b"phases ") == 1 and log.endswith(
                    f"pairbench write 4 {clients}\nREADY\n\n{marker}\n!\n verified\n$ ".encode()), row)
                require(reboot.endswith(f"pairbench check 4 {clients}\nchecked\n$ ".encode()), row)
            record = dict(arch=arch, stage=stage, clients=clients)
            for key in ("wait", "held", "write", "ack", "other"):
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
