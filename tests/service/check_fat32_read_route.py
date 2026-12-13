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
    rows = [row for row in csv.DictReader(source)
            if (row["backend"], row["boot"]) == ("fat32", "cold")]
read, = [row for row in rows if row["phase"] == "read"]
eof, = [row for row in rows if row["phase"] == "eof"]
require(read["app_rc"] == "8" and read["fs_received"] == "3" and
        [read[k] for k in ("block_reads", "block_writes", "block_from_fs", "other_device_io")]
        == ["1", "0", "1", "0"], "bad FAT32 read row")
require(eof["app_rc"] == "0" and not eof["fs_received"] and
        all(eof[k] == "0" for k in ("block_reads", "block_writes", "block_from_fs", "other_device_io")),
        "bad FAT32 EOF row")
serial = (out / "kernel-route-fat32-cold.txt").read_text()
events, count = phase("read")
app, fs, blk = (read[key] for key in ("app_pid", "fs_pid", "blk_pid"))
require(count == 8 and len(events) == 2 and events[0][:5] == ["route", "fs", fs, app, "3"],
        "cold FAT32 payload read did not reach SVC_FS")
request, reply = events
require(request[6] in ("0", "512") and request[7] == "8" and reply == ["route", "blk", fs, blk, "1", "3", request[5], "1"],
        "cold FAT32 payload block completion did not match the file request")
events, count = phase("cross")
requests = [line for line in events if line[:2] == ["route", "fs"]]
actors = [line.split()[2:] for line in serial.splitlines() if line.startswith("route actors ")]
require(len(actors) == 2 and actors[0] == [app, fs, blk] and actors[1][1:] == [fs, blk],
        "incorrect FAT32 actor identities")
cross = actors[1][0]
require(count == 522 and len(requests) == 3 and
        all(req[2] == fs and req[4] == "3" for req in requests) and
        all(req[3] == cross for req in requests) and cross != app and
        [int(req[6]) % 512 for req in requests] == [509, 0, 0] and
        [req[7] for req in requests] == ["3", "512", "7"] and
        len({req[5] for req in requests}) == 3,
        "nonaligned alias read did not follow three separate FAT32 cluster mappings")
positions = [int(req[5]) * 1024 + int(req[6]) for req in requests]
require(positions[1] != positions[0] + 3 and positions[2] != positions[1] + 512,
        "expected interleaved FAT32 clusters")
require(phase("tail") == ([["route", "fs", fs, cross, "3", requests[2][5],
                            str(int(requests[2][6]) + 7), "9"]], 9),
        "shared offset did not advance after the cross-cluster read")
for name in ("eof", "cross-eof"):
    require(phase(name) == ([], 0), f"{name}: unexpected request or block I/O")
print(f"FAT32: NEXTDATA, EOF 0, block {request[5]}, PID {app} -> {fs} -> {blk}; "
      "dup cross-cluster read 522, tail 9, shared EOF 0")
