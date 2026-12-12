"""Verify a cold FAT32 payload read and a fragmented read through a dup alias."""

import csv
from pathlib import Path
import sys


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def phase(name):
    body = serial.split(f"route begin {name}\n", 1)[1]
    lines, result = body.split("route end ", 1)
    return [line.split() for line in lines.splitlines()], int(result.splitlines()[0])


out = Path(sys.argv[1])
with (out / "routes.csv").open(newline="") as source:
    read, = [row for row in csv.DictReader(source)
             if (row["backend"], row["boot"], row["phase"]) == ("fat32", "cold", "read")]
serial = (out / "kernel-route-fat32-cold.txt").read_text()
events, count = phase("read")
app, fs, blk = (read[key] for key in ("app_pid", "fs_pid", "blk_pid"))
require(count == 8 and len(events) == 2 and events[0][:5] == ["route", "fs", fs, app, "3"],
        "cold FAT32 payload read did not reach SVC_FS")
request, reply = events
require(request[7] == "8" and reply == ["route", "blk", fs, blk, "1", "3", request[5], "1"],
        "cold FAT32 payload block completion did not match the file request")
events, count = phase("cross")
requests = [line for line in events if line[:2] == ["route", "fs"]]
require(count == 522 and len(requests) == 3 and
        all(req[2] == fs and req[4] == "3" for req in requests) and
        len({req[3] for req in requests}) == 1 and requests[0][3] != app and
        [req[7] for req in requests] == ["3", "512", "7"] and
        len({req[5] for req in requests}) == 3,
        "nonaligned alias read did not follow three separate FAT32 cluster mappings")
require(phase("tail")[1] == 9, "shared offset did not advance after the cross-cluster read")
for name in ("eof", "cross-eof"):
    require(phase(name) == ([], 0), f"{name}: unexpected request or block I/O")
print(f"FAT32: NEXTDATA, EOF 0, block {request[5]}, PID {app} -> {fs} -> {blk}; "
      "dup cross-cluster read 522, tail 9, shared EOF 0")
