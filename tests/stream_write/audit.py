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
SPAN = {1: WRITE, 2: 0x460D, 3: 0x460E}


def contents(dev, tail=0, large=False):
    unit = 512 if dev == 3 else 1024
    n = ((12 if tail >= 53 else 1) * unit + tail) if tail else (269 * 1024 + 35 if large else 13 * 1024 + 37)
    data = bytearray((17 * i + (tail or dev)) % 251 + 1 for i in range(n))
    if not tail:
        start = 509 if dev == 3 else 1019
        data[start:start+2060] = b"P" * 2060
        data += b"XY"
    return data


def root_file(disk, name):
    magic, total, count, _, _, log, itable, bitmap = struct.unpack_from("<8I", disk, 1024)
    require(magic == 0x10203040 and disk[log*1024:log*1024+4] == bytes(4), "root geometry/log")

    def read(ino):
        size, *blocks = struct.unpack_from("<I13I", disk, itable * 1024 + ino * 64 + 8)
        indirect = blocks.pop()
        if indirect:
            blocks.extend(struct.unpack_from("<256I", disk, indirect * 1024))
        blocks = blocks[:(size + 1023)//1024]
        used = blocks + ([indirect] if indirect else [])
        require(len(blocks) == (size + 1023)//1024 and bool(indirect) == (len(blocks) > 12) and
                len(set(used)) == len(used) and all(total - count <= b < total and
                disk[bitmap*1024 + b//8] & (1 << (b%8)) for b in used), "xv6 mapping/bitmap")
        data = b"".join(disk[b*1024:b*1024+1024] for b in blocks)
        if indirect:
            blocks[12] |= indirect << 32
        return data[:size], blocks

    ino, = [ino for ino, raw in struct.iter_unpack("<H14s", read(1)[0])
            if ino and raw.rstrip(b"\0") == name.encode()]
    return ino, *read(ino)


def ext_file(path, name):
    result = subprocess.check_output(["debugfs", "-R", f"stat /{name}", path],
                                     env={**os.environ, "LC_ALL": "C"}, stderr=subprocess.DEVNULL)
    ino = int(re.search(rb"Inode: +(\d+)", result)[1])
    size = int(re.search(rb"Size: +(\d+)", result)[1])
    volume = Ext2Image(path.read_bytes())
    blocks = [volume.block_of(ino, off) for off in range(0, size, 1024)]
    require(0 not in blocks and len(set(blocks)) == len(blocks), "ext2 hole or reused data block")
    data = b"".join(volume.data[b*1024:b*1024+1024] for b in blocks)
    start = volume.inode_table * 1024 + (ino-1) * volume.inode_size
    single, outer = struct.unpack_from("<II", volume.data, start+88)
    if len(blocks) > 12:
        blocks[12] |= single << 32
    if len(blocks) > 268:
        inner, = struct.unpack_from("<I", volume.data, outer*1024)
        blocks[268] |= (inner << 32) | (outer << 48)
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


def spans(unit, off, length, batch=False):
    while length:
        n = min(length, unit - off % unit)
        if batch and off % 4096 == 0 and length >= 4096:
            n = 4096
        yield off, n
        off += n
        length -= n


def audit_case(lines, dev, tail, ino, targets, fat, large=False, batch=False, unified=False):
    grow, patch = (SPAN[dev], SPAN[dev]) if unified else (GROW[dev], PATCH[dev])
    unit = 512 if dev == 3 else 1024
    boundary = unit * (12 if tail >= 53 else 1)
    n = boundary + tail if tail else (269 * 1024 + 35 if large else 13 * 1024 + 37)
    first, *body, last = lines
    cmd, a, b, app, old = first.split()[1:]
    app, old = int(app), int(old)
    require((cmd, int(a), int(b)) == ("begin" if tail else "seed", dev, tail or n), first)
    new = int(last.split()[-1]) if tail else old
    require(min(old, app, new) > 0 and app not in (old, new) and
            (old != new) == (tail in (23, 31)), "service generation")
    tokens = []
    cursor = iter(body)

    def rx(server, op, off, size, identity=None, arg=0):
        line = next(cursor)
        require(line.startswith("stream rx "), line)
        fs, caller, token, code, rid, start, count, last = map(int, line.split()[2:])
        require((fs, caller, code, start, count, last) == (server, app, op, off, size, arg) and
                (identity is None or rid == identity) and (1 << 63) <= token < (1 << 64), line)
        tokens.append(token)
        return token, rid

    def admission(token, off, size, tag):
        line = next(cursor)
        require(line.startswith("stream admit "), line)
        seen, original, applied, result = map(int, line.split()[2:])
        require(token == seen and original > 0, line)
        if dev == 3 and tag in (43, 47) and original != targets[off // unit]:
            # The FAT scan hint can advance after a refused allocation.
            require(2 <= original < 2 + (len(fat.data) - fat.start) // 512 and
                    struct.unpack_from("<I", fat.data, fat.fat + original * 4)[0] == 0,
                    "rejected FAT cluster leaked")
        else:
            require(original == targets[off // unit], line)
            if dev == 1 and size == 4096:
                b = off // unit
                require(targets[b+1:b+4] == [original+i for i in range(1, 4)], line)
        data = original & 0xffffffff
        changed = {3: original + 1, 43: original | (1 << 32), 47: targets[0],
                   53: data << 32 | data, 59: targets[0] << 32 | data}
        expected = -2 if dev == 1 else {43: -3, 47: -4, 53: -1, 59: -4}.get(tag)
        proposal = (changed[tag], expected) if tag in changed else (original, size)
        require((applied, result) == proposal, line)

    token, _ = rx(old, FIRST, ino, unit, dev)
    admission(token, 0, unit, 0)
    pieces = [(grow, off, size, tail if off == boundary else 0)
              for off, size in spans(unit, unit, n-unit, batch and dev == 1)]
    if tail and tail != 31:
        pieces.append((grow, boundary, tail, 0))
    if not tail:
        pieces.append((grow, n, 2, 0))
        if dev == 1:
            pieces.append((WRITE, 0, 3, 3))
        pieces.extend((patch, off, size, 0) for off, size in spans(unit, 509 if dev == 3 else 1019, 2060))
    ids = set()
    fs = old
    for op, off, size, cut in pieces:
        token, rid = rx(fs, op, off, size, None if dev == 1 else ino, ino if dev == 1 else 0)
        marker = f"stream inject {dev} {cut} {token}"
        if cut and cut != 31:
            require(next(cursor) == marker, marker)
        if dev == 1:
            require(rid not in ids and rid >> 32 and rid & 0xffffffff, "duplicate/invalid write ID")
            ids.add(rid)
        if op == grow and cut != 23:
            admission(token, off, size, cut)
        if cut == 31:
            require(next(cursor) == marker, marker)
        if cut in (23, 31):
            fs = new
            if dev == 1:
                rx(fs, STATUS, off, size, rid)
        if dev == 1:
            rx(fs, ACK, off, size, rid, -2 if cut and cut != 31 else size)
        if cut in (23, 43, 53):
            require(next(cursor) == f"stream result {boundary}", "wrong partial count")
    if tail and tail not in (23, 43, 53):
        require(next(cursor) == f"stream result {n}", "wrong completed count")
    require(next(cursor, None) is None, "extra write events")
    return tokens


def audit_layout(out):
    text = (out / "layout.log").read_text()
    cold = (out / "layoutcold.log").read_text()
    require("stream PASS layout\n" in text and "stream PASS layoutcold\n" in cold, "layout guest")
    check = (out / "layout.fsck").read_text()
    require("Pass 5: Checking group summary information" in check and
            "WARNING" not in check and "ERROR" not in check, "ext2 consistency")
    marker, = [s for s in text.splitlines() if s.startswith("stream layout ")]
    app, fs, ino = map(int, marker.split()[2:])
    rows = iter(x for x in text.split(marker)[1].splitlines() if x.startswith("stream "))
    before = Ext2Image((out / "sparse.ext2").read_bytes())
    after = Ext2Image((out / "layoutcold.ext2").read_bytes())
    fat = FatImage(out / "layout.fat.gz")
    first, data, chain = fat_file(fat, "split")
    guard, payload, other = fat_file(fat, "guard")
    require(chain == [first, first+2] and other == [first+1] and payload == b"stay" and
            data == b"S"*512 + b"edit" + b"S"*508, (chain, guard))
    tokens = set()
    for dev, off in [(2, 2048), (2, 13312), (2, 274432), (3, 512)]:
        target = after.block_of(ino, off) if dev == 2 else chain[1]
        rx, admit = next(rows), next(rows)
        token = int(rx.split()[4])
        require(token >= 1 << 63 and token not in tokens and
                rx == f"stream rx {fs} {app} {token} {SPAN[dev]} {ino if dev == 2 else first} {off} 4 0"
                and admit == f"stream admit {token} {target} {target} 4", (rx, admit))
        tokens.add(token)
    require(list(rows) == ["stream PASS layout"], "extra operations")
    for index in range(269):
        off = index*1024
        old, new = before.block_of(ino, off), after.block_of(ino, off)
        if index in (2, 13):
            require(not old and new, "sparse allocation")
        else:
            require(old == new and (index != 268 or old), "unwanted remapping")
        if new:
            want = bytearray(before.data[old*1024:(old+1)*1024] if old else bytes(1024))
            if index in (2, 13, 268):
                want[:4] = b"edit"
            require(after.data[new*1024:(new+1)*1024] == want, (index, new))
    print("layout PASS: direct and indirect holes, second-level overwrite, fragmented FAT and neighbor")


def check_guest(out, mode):
    text = (out / f"{mode}.log").read_text()
    require(text.count(f"stream PASS {mode}\n") == 1 and
            not any(x in text for x in ("stream FAIL", "panic:", "kerneltrap")), mode)
    return text


def audit(out):
    batch = (out / "append.txt").exists()
    unified = (out / "spans.txt").exists()
    if unified:
        audit_layout(out)
    if batch:
        require((out / "append.txt").read_text() == "4096\n", out)
    for mode in ("normal", "fault", "cold"):
        check_guest(out, mode)
    root = (out / "cold.xv6").read_bytes()
    fat = FatImage(out / "cold.fat.gz")
    rows = [s for s in (out / "fault.log").read_text().splitlines() if s.startswith("stream ")]
    tokens = []
    for dev in (1, 2, 3):
        for tail in (0, 23, 31, 43, 47) + ((53, 59) if dev in (1, 2) else ()):
            name = "flow" + (str(tail) if tail else "")
            if dev == 1:
                ino, actual, targets = root_file(root, name)
            elif dev == 2:
                ino, actual, targets = ext_file(out / "cold.ext2", name)
            else:
                ino, actual, targets = fat_file(fat, name)
            require(contents(dev, tail) == actual, f"{dev}/{name}: disk bytes")
            finish = next(i+1 for i, row in enumerate(rows) if row.startswith(("stream end ", "stream patched ")))
            tokens.extend(audit_case(rows[:finish], dev, tail, ino, targets, fat, batch=batch, unified=unified))
            del rows[:finish]
    require(rows == ["stream PASS fault"] and tokens == sorted(set(tokens)), "unexpected events or reused token")
    count, size = audit_large(out, unified)
    print(f"stream audit PASS: {len(tokens)} requests, 19 files, 6 exits, 11 rejected claims, "
          f"plus {count} requests for {size} bytes via ext2 double indirection")


def audit_large(out, unified):
    text = check_guest(out, "large")
    check_guest(out, "largecold")
    ino, data, blocks = ext_file(out / "largecold.ext2", "flow")
    require(data == contents(2, large=True) and len(blocks) == 270, "double indirect contents")
    rows = [s for s in text.splitlines() if s.startswith("stream ")]
    require(rows and rows[-1] == "stream PASS large", "missing large write result")
    if unified:
        # One receive and one admission per block, the two-byte append and
        # each span of the unaligned patch. A guest PASS alone is insufficient.
        expected = len(blocks) + 1 + len(list(spans(1024, 1019, 2060)))
        rx = sum(row.startswith("stream rx ") for row in rows)
        admitted = sum(row.startswith("stream admit ") for row in rows)
        require((rx, admitted) == (expected, expected),
                f"large trace incomplete: rx={rx} admit={admitted}, expected {expected} each")
    large = audit_case(rows[:-1], 2, 0, ino, blocks, None, True, unified=unified)
    require(large == sorted(set(large)), "large write token reuse")
    return len(large), len(data)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
