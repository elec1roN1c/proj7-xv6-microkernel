"""Replay the guest trace against three stopped volumes without starting QEMU."""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from service.audit_root_write import require
from service.check_ext2_read_route import Ext2Image
from service.fat_snapshot import FatImage

WRITE, STATUS, ACK, FIRST = 0x4602, 0x4603, 0x4604, 0x4608
GROW = {1: WRITE, 2: 0x460B, 3: 0x460C}
PATCH = {1: WRITE, 2: 0x4609, 3: 0x460A}


def contents(dev, tail=0, large=False):
    unit = 512 if dev == 3 else 1024
    n = (unit + tail) if tail else (269 * 1024 + 35 if large else 13 * 1024 + 37)
    data = bytearray((17 * i + (tail or dev)) % 251 + 1 for i in range(n))
    if not tail:
        start = 509 if dev == 3 else 1019
        data[start:start+2060] = b"P" * 2060
        data += b"XY"
    return data


def root_file(disk, name):
    magic, _, _, _, _, log, itable, _ = struct.unpack_from("<8I", disk, 1024)
    require(magic == 0x10203040 and disk[log*1024:log*1024+4] == bytes(4), "root geometry/log")

    def read(ino):
        size, *blocks = struct.unpack_from("<I13I", disk, itable * 1024 + ino * 64 + 8)
        indirect = blocks.pop()
        if indirect:
            blocks.extend(struct.unpack_from("<256I", disk, indirect * 1024))
        return b"".join(disk[b*1024:b*1024+1024] for b in blocks[:(size+1023)//1024])[:size]

    ino, = [ino for ino, raw in struct.iter_unpack("<H14s", read(1))
            if ino and raw.rstrip(b"\0") == name.encode()]
    return ino, read(ino)


def ext_file(path, name):
    result = subprocess.check_output(["debugfs", "-R", f"stat /{name}", path],
                                     env={**os.environ, "LC_ALL": "C"}, stderr=subprocess.DEVNULL)
    ino = int(re.search(rb"Inode: +(\d+)", result)[1])
    size = int(re.search(rb"Size: +(\d+)", result)[1])
    volume = Ext2Image(path.read_bytes())
    blocks = [volume.block_of(ino, off) for off in range(0, size, 1024)]
    require(0 not in blocks and len(set(blocks)) == len(blocks), "ext2 hole or reused data block")
    data = b"".join(volume.data[b*1024:b*1024+1024] for b in blocks)
    return ino, data[:size], blocks


def fat_file(volume, name):
    ino = volume.first(name.upper().encode())
    directory = volume.data[volume.start:volume.start+512]
    size, = [struct.unpack_from("<I", directory, pos+28)[0] for pos in range(0, 512, 32)
             if directory[pos:pos+11].upper() == name.upper().encode().ljust(11)]
    data, clusters = bytearray(), []
    for off in range(0, size, 512):
        block, within, _ = volume.locate(ino, off)
        pos = block * 1024 + within
        data += volume.data[pos:pos+512]
        clusters.append(2 + (pos - volume.start) // 512)
    require(len(set(clusters)) == len(clusters), "FAT32 reused cluster")
    return ino, data[:size], clusters


def spans(unit, off, length):
    while length:
        n = min(length, unit - off % unit)
        yield off, n
        off += n
        length -= n


def audit_case(lines, dev, tail, ino, targets):
    unit = 512 if dev == 3 else 1024
    n = unit + tail if tail else 13 * 1024 + 37
    first, *body, last = lines
    cmd, a, b, app, old = first.split()[1:]
    app, old = int(app), int(old)
    require((cmd, int(a), int(b)) == ("begin" if tail else "seed", dev, tail or n), first)
    new = int(last.split()[-1]) if tail else old
    require(min(old, app, new) > 0 and app not in (old, new) and
            (old != new) == (tail in (23, 31)), "service generation")
    tokens = []
    cursor = iter(body)

    def rx(server, op, off, size, identity=None):
        line = next(cursor)
        require(line.startswith("stream rx "), line)
        fs, caller, token, code, rid, start, count = map(int, line.split()[2:])
        require((fs, caller, code, start, count) == (server, app, op, off, size) and
                (identity is None or rid == identity) and (1 << 63) <= token < (1 << 64), line)
        tokens.append(token)
        return token, rid

    def admission(token, off, size, tag):
        line = next(cursor)
        require(line.startswith("stream admit "), line)
        seen, original, applied, result = map(int, line.split()[2:])
        require(token == seen and original > 0, line)
        if tag == 43:
            require(applied == original | (1 << 32) and result == -3, line)
        elif tag == 47:
            require(applied == targets[0] and result == -4, line)
        else:
            require(original == applied == targets[off // unit] and result == size, line)

    rx(old, FIRST, ino, unit, dev)
    pieces = [(GROW[dev], off, size) for off, size in spans(unit, unit, n-unit)]
    if tail in (23, 43, 47):
        pieces += pieces
    if not tail:
        pieces.append((GROW[dev], n, 2))
        pieces.extend((PATCH[dev], off, size) for off, size in spans(unit, 509 if dev == 3 else 1019, 2060))
    ids = set()
    for j, (op, off, size) in enumerate(pieces):
        token, rid = rx(old if j == 0 else new, op, off, size, None if dev == 1 else ino)
        cut = tail if j == 0 else 0
        marker = f"stream inject {dev} {tail} {token}"
        if cut and cut != 31:
            require(next(cursor) == marker, marker)
        if dev == 1:
            require(rid not in ids and rid >> 32 and rid & 0xffffffff, "duplicate/invalid write ID")
            ids.add(rid)
        elif op == GROW[dev] and cut != 23:
            admission(token, off, size, cut)
        if cut == 31:
            require(next(cursor) == marker, marker)
        if dev == 1:
            if cut:
                rx(new, STATUS, off, size, rid)
            rx(new, ACK, off, size, rid)
        if cut in (23, 43):
            require(next(cursor) == f"stream result {unit}", "wrong partial count")
    if tail and tail not in (23, 43):
        require(next(cursor) == f"stream result {n}", "wrong completed count")
    require(next(cursor, None) is None, "extra write events")
    return tokens


def audit(out):
    for mode in ("normal", "fault", "cold", "large", "largecold"):
        text = (out / f"{mode}.log").read_text()
        require(text.count(f"stream PASS {mode}\n") == 1 and
                not any(x in text for x in ("stream FAIL", "panic:", "kerneltrap")), mode)
    root = (out / "cold.xv6").read_bytes()
    fat = FatImage(out / "cold.fat.gz")
    rows = [s for s in (out / "fault.log").read_text().splitlines() if s.startswith("stream ")]
    tokens = []
    for dev in (1, 2, 3):
        for tail in ((0, 23, 31) if dev == 1 else (0, 23, 31, 43, 47)):
            name = "flow" + (str(tail) if tail else "")
            if dev == 1:
                ino, actual = root_file(root, name)
                targets = []
            elif dev == 2:
                ino, actual, targets = ext_file(out / "cold.ext2", name)
            else:
                ino, actual, targets = fat_file(fat, name)
            require(contents(dev, tail) == actual, f"{dev}/{name}: disk bytes")
            finish = next(i+1 for i, row in enumerate(rows) if row.startswith(("stream end ", "stream patched ")))
            tokens.extend(audit_case(rows[:finish], dev, tail, ino, targets))
            del rows[:finish]
    require(rows == ["stream PASS fault"] and tokens == sorted(set(tokens)), "unexpected events or reused token")
    _, data, blocks = ext_file(out / "largecold.ext2", "flow")
    require(data == contents(2, large=True) and len(blocks) == 270, "double indirect contents")
    print(f"stream audit PASS: {len(tokens)} requests, 13 files, 6 exits, 4 rejected claims, "
          f"plus {len(data)} bytes via ext2 double indirection")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
