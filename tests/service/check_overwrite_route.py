"""Correlate each mounted overwrite with its cold mapping and block reply."""
import csv
import gzip
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_ext2_read_route import Ext2Image
from fat_snapshot import FatImage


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
    v1_lines = [line.split() for line in reads
                if line.startswith(f"route read {actors[1]} {actors[0]} ")] if backend == "ext2" else []
    if dev == 2:
        require(len(v1_lines) == 1, "missing v1 request")
        snap = out / "kernel-route-ext2-cold.ext2"
        gz = out / "kernel-route-ext2-cold.ext2.gz"
        data = snap.read_bytes() if snap.exists() else gzip.decompress(gz.read_bytes())
        image = Ext2Image(data)
        maps = []
        for w in v1_lines:
            if len(w) >= 10 and w[4] == "4" and w[8] == str(dev):
                inum, off = int(w[5]), int(w[6])
                maps.append((image.block_of(inum, off), off % 1024, inum, off))
        if not spans:
            require(lines[0] == f"route map {app} {inum} {off} {maps[0][0]}", "write mapping mismatch")
            lines = lines[1:]
    else:
        image = FatImage(out / "cold.fat.gz")
        first = image.first(b"RT      BIN" if name == "overwrite" else b"CROSS   BIN")
        maps = []
        for line in reads:
            if line.startswith(f"route fs {actors[1]} {actors[0]} 5 {first} "):
                block, start, _ = image.locate(first, int(line.split()[6]))
                maps.append((block, start, first, int(line.split()[6])))
    require(rc == sum(sizes) and len(lines) == 4 * len(sizes) and len(maps) >= len(sizes),
            f"{backend} {name} lacks matched token, receipt and target write")
    op = (0x460d if spans else 0x4609) + dev - 2
    tokens = set()
    for i, size in enumerate(sizes):
        token, request, proposal, completion = lines[4*i:4*i+4]
        block, start, inode, off = maps[i]
        target = block * 1024 + start
        if spans:
            target = block if dev == 2 else 2 + (target-image.start)//512
        require(token.startswith("route token ") and int(token.split()[2]) >= 1 << 63
                and token not in tokens, f"bad or repeated token {token}")
        tokens.add(token)
        require(request == f"route fs {fs} {app} {op} {inode} {off} {size}" and
                proposal == f"route target {fs} {token.split()[2]} {target}" and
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
spans = (out / "spans.txt").exists()
with (out / "routes.csv").open() as table:
    rows = list(csv.DictReader(table))
check("ext2", 2, "overwrite", [4], "read")
check("fat32", 3, "overwrite", [4], "read")
check("fat32", 3, "cross-write", [3, 5], "cross")
