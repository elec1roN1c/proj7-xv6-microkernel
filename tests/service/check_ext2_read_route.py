"""Check app -> SVC_FS -> SVC_BLOCK and EOF in A's cold ext2 route trace."""

import csv
from pathlib import Path
import sys


def require(ok, message):
    if not ok:
        raise SystemExit(message)


out = Path(sys.argv[1])
with (out / "routes.csv").open(newline="") as source:
    rows = {
        row["phase"]: row
        for row in csv.DictReader(source)
        if row["backend"] == "ext2" and row["boot"] == "cold"
    }
read, eof = rows["read"], rows["eof"]
require(read["app_rc"] == "8" and eof["app_rc"] == "0", "ext2 application read or EOF failed")
require(read["fs_received"] == "2" and read["block_from_fs"] == "1",
        "cold ext2 read did not reach SVC_FS and complete a block read from it")
require(not eof["fs_received"], "EOF sent an unnecessary filesystem service request")
for field in ("block_reads", "block_writes", "block_from_fs", "other_device_io"):
    require(eof[field] == "0", f"EOF performed unexpected block I/O ({field})")

serial = (out / "kernel-route-ext2-cold.txt").read_text()
require(serial.count("route begin eof\n") == 1 and "route begin eof\nroute end 0\n" in serial,
        "ext2 serial EOF must contain no requests or block completions")
body = serial.split("route begin read\n", 1)[1].split("route end ", 1)[0]
events = [line.split() for line in body.splitlines() if line.startswith(("route fs ", "route blk "))]
require(len(events) == 2, "unexpected cold ext2 read trace")
request, completion = events
require(request[:5] == ["route", "fs", read["fs_pid"], read["app_pid"], "2"],
        "filesystem service did not receive the app request")
require(request[6:] == ["0", "8"], "expected one eight-byte read at offset zero")
require(completion == ["route", "blk", read["fs_pid"], read["blk_pid"], "1", "2", request[5], "1"],
        "successful ext2 block reply must match the block requested by SVC_FS")
print(f"ext2 cold read: NEXTDATA, EOF 0, EXT2DEV block {request[5]}, "
      f"PID {read['app_pid']} -> {read['fs_pid']} -> {read['blk_pid']}")
