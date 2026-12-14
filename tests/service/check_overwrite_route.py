"""Correlate each mounted overwrite with its cold mapping and block reply."""
import csv
from pathlib import Path
import sys


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def phase(serial, name):
    head, body = serial.split(f"route begin {name}\n")
    actors = head.rsplit("route actors ", 1)[1].splitlines()[0].split()
    body, rc = body.split("route end ", 1)
    return actors, body.splitlines(), int(rc.splitlines()[0])


def check(backend, dev, name, sizes, read_phase):
    new = (out / f"kernel-route-{backend}-new.txt").read_text()
    cold = (out / f"kernel-route-{backend}-cold.txt").read_text()
    (app, fs, blk), lines, rc = phase(new, name)
    actors, reads, _ = phase(cold, read_phase)
    maps = [line.split()[5:7] for line in reads
            if line.startswith(f"route fs {actors[1]} {actors[0]} {dev} ")]
    require(rc == sum(sizes) and len(lines) == 3 * len(sizes) and len(maps) >= len(sizes),
            f"{backend} {name} lacks matched token, receipt and target write")
    op = 0x4605 if dev == 2 else 0x4606
    tokens = set()
    for i, size in enumerate(sizes):
        token, request, completion = lines[3*i:3*i+3]
        block, start = maps[i]
        require(token.startswith("route token ") and int(token.split()[2]) >= 1 << 63
                and token not in tokens, f"bad or repeated token {token}")
        tokens.add(token)
        require(request == f"route fs {fs} {app} {op} {block} {start} {size}" and
                completion == f"route blk {fs} {blk} 2 {dev} {block} 1",
                f"{backend}: wrong write request or completion for {block}+{start}")
    if name == "overwrite":
        row, = [r for r in rows if (r["backend"], r["boot"], r["phase"]) ==
                (backend, "new", name)]
        require([row[k] for k in ("app_rc", "app_pid", "fs_pid", "blk_pid", "fs_received",
                                  "block_reads", "block_writes", "block_from_fs", "other_device_io")]
                == ["4", app, fs, blk, str(op), "0", "1", "1", "0"], "incorrect overwrite row")
    print(f"{backend} {name} PASS, bytes {sizes}, PID {app} -> {fs} -> {blk}")


out = Path(sys.argv[1])
with (out / "routes.csv").open() as table:
    rows = list(csv.DictReader(table))
check("ext2", 2, "overwrite", [4], "read")
check("fat32", 3, "overwrite", [4], "read")
check("fat32", 3, "cross-write", [3, 5], "cross")
