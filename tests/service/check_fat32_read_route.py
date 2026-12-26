"""Verify a cold FAT32 payload read and a fragmented read through a dup alias."""

import csv
from pathlib import Path
import sys

from fat_snapshot import FatImage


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
require(read["app_rc"] == "8" and read["fs_received"] == "5" and
        [read[k] for k in ("block_reads", "block_writes", "block_from_fs", "other_device_io")]
        == ["1", "0", "1", "0"], "bad FAT32 read row")
require(eof["app_rc"] == "0" and not eof["fs_received"] and
        all(eof[k] == "0" for k in ("block_reads", "block_writes", "block_from_fs", "other_device_io")),
        "bad FAT32 EOF row")
serial = (out / "kernel-route-fat32-cold.txt").read_text()
image = FatImage(out / "cold.fat.gz")
app, fs, blk = (read[key] for key in ("app_pid", "fs_pid", "blk_pid"))
tokens = set()


def check_phase(name, sender, first, spans):
    events, count = phase(name)
    require(count == sum(size for _, size, _ in spans), f"{name}: wrong result")
    for offset, size, completions in spans:
        args = ["5", str(first), str(offset), str(size)]
        require(len(events) >= 2 and events.pop(0) == ["route", "fs", fs, sender, *args],
                f"{name}: wrong logical request at {offset}")
        receipt = events.pop(0)
        require(receipt[:-1] == ["route", "read", fs, sender, *args, "3"],
                f"{name}: wrong receipt at {offset}")
        token = int(receipt[-1])
        require(1 << 63 <= token < 1 << 64 and token not in tokens, "invalid token")
        tokens.add(token)
        for block in completions:
            require(events and events.pop(0) == ["route", "blk", fs, blk, "1", "3", str(block), "1"],
                    f"{name}: missing or unrelated block {block}")
    require(not events, f"{name}: extra activity")


first = image.first(b"RT      BIN")
block, start, _ = image.locate(first, 0)
pos = block * 1024 + start
require(image.data[pos:pos+8] == b"NEXTDATA", "wrong cold data")
check_phase("read", app, first, [(0, 8, [block])])
actors = [line.split()[2:] for line in serial.splitlines() if line.startswith("route actors ")]
require(len(actors) == 2 and actors[0] == [app, fs, blk] and actors[1][1:] == [fs, blk],
        "incorrect FAT32 actor identities")
cross = actors[1][0]
first = image.first(b"CROSS   BIN")
spans = [image.locate(first, offset) for offset in (509, 512, 1024)]
positions = [b * 1024 + start for b, start, _ in spans]
require(cross != app and positions[1] != positions[0] + 3 and positions[2] != positions[1] + 512,
        "expected interleaved FAT32 clusters and a new client")
# The first FAT block belongs to the root and this short chain. Older builds
# fetch it during the cross-cluster read. A volume probe must account for it
# before the mount returns, with the same file and block services.
fat = image.fat // 1024
require(spans[1][2] == spans[2][2] == {fat}, "unexpected FAT footprint")
before, mounted, _ = serial.partition("mount: fat32 on /rtmnt dev 3\n")
require(mounted, "missing FAT32 mount")
trace = [line.split() for line in before.splitlines()]
probe = [row for row in trace if (row[:2] == ["route", "blk"] and row[5:6] == ["3"]) or
         (row[:2] == ["route", "fs"] and row[4:5] == ["13"])]
table = [fat]
tracked = image.data[3:11] == b"P7XV6O01"
if probe or tracked:
    blocks = [0, 15, fat] if tracked else [0, fat]
    count = 1 + len(blocks)
    require(len(probe) == count and probe == trace[-count:], "incomplete or repeated FAT32 probe")
    lookup, request = trace[-count-1:-count+1]
    kind = str(int.from_bytes(b"fat32", "little"))
    require(lookup[:3] == ["route", "fs", fs] and lookup[4:5] == ["8"] and
            request == ["route", "fs", fs, lookup[3], "13", "3", kind, "0"] and
            probe[1:] == [["route", "blk", fs, blk, "1", "3", str(b), "1"] for b in blocks],
            "wrong FAT32 mount fetches")
    table = []
check_phase("cross", cross, first, [(509, 3, []), (512, 512, [*table, spans[1][0]]),
                                    (1024, 7, [spans[2][0]])])
check_phase("tail", cross, first, [(1031, 9, [])])
for name in ("eof", "cross-eof"):
    require(phase(name) == ([], 0), f"{name}: unexpected request or block I/O")
print(f"FAT32: NEXTDATA, block {block}, PID {app} -> {fs} -> {blk}, "
      f"dup 522 bytes at {positions}, tail 9, shared EOF 0")
