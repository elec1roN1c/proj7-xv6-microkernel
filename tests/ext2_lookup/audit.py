"""Replay the test-only pre-injection replies against all three disk fixtures."""
import os
from pathlib import Path
import re
import subprocess
import sys
import struct

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from service.fat_snapshot import FatImage


def audit(out):
    volume = out / "fixture.ext2"

    def inode(path):
        stat = subprocess.check_output(["debugfs", "-R", f"stat {path}", volume], text=True,
                                       env={**os.environ, "LC_ALL": "C"}, stderr=subprocess.DEVNULL)
        if path == "/" and int(re.search(r"Size: +(\d+)", stat)[1]) <= 1024:
            raise ValueError("fixture does not span directory blocks")
        return int(re.search(r"Inode: +(\d+)", stat)[1])

    root = inode("/")
    exact, alias = inode("/abcdefghijklmn"), inode("/longalias12345-extra")
    child, target = inode("/sub"), inode("/sub/target")
    expected = [(root, exact)] * 8 + [(root, alias), (root, 0), (root, child),
                                     (child, target), (child, target), (root, exact)]
    verify(out, "lookup", expected)
    print(f"ext2 root={root} exact={exact} alias={alias} child={child} target={target}")
    listing = subprocess.check_output(["debugfs", "-R", "ls -p /", volume], text=True,
                                      stderr=subprocess.DEVNULL)
    return [(int(row[1]), row[5][:14]) for line in listing.splitlines() if line.startswith("/")
            for row in [line.split("/")] if int(row[1])]


def audit_fat(out):
    disk = FatImage(out / "fixture.fat.gz")
    root, = struct.unpack_from("<I", disk.data, 44)

    def entry(parent, index, short):
        block, start, _ = disk.locate(parent, index * 32)
        pos = block * 1024 + start
        if disk.data[pos:pos+11] != short.ljust(11):
            raise ValueError(f"wrong FAT32 entry at {pos}")
        high, low = struct.unpack_from("<H4xH", disk.data, pos + 20)
        first = high << 16 | low
        disk.locate(first, 0)
        return first << 32 | pos

    long = entry(root, 2, b"LONGFI~1TXT")
    short = entry(root, 4, b"SHORTL~1TXT")
    sub = entry(root, 5, b"SUB")
    child = sub >> 32
    first = entry(child, 2, b"A")
    last = entry(child, 16, b"O")
    for result, byte in ((first, ord("a")), (last, ord("Z"))):
        block, start, _ = disk.locate(result >> 32, 0)
        if disk.data[block * 1024 + start] != byte:
            raise ValueError("recreated directory entry has wrong contents")
    expected = [(root, long)] * 8 + [(root, short), (root, 0), (root, sub),
                                    (child, last), (root, sub), (child, first)]
    verify(out, "fatlookup", expected)
    print(f"fat32 root={root} sub={child} recreated={last >> 32}")
    names = [(long >> 32, "longfilename.t"), (short >> 32, "ShortLong.txt"), (child, "sub")]
    nested = [(child, "."), (root, "..")]
    for i, letter in enumerate("ABCDEFGHIJKLMNO", 2):
        nested.append((entry(child, i, letter.encode()) >> 32, letter.lower()))
    return names, nested


def audit_root(out):
    disk = (out / "fixture.xv6").read_bytes()
    magic, size, blocks, ninodes, _, _, itable, _ = struct.unpack_from("<8I", disk, 1024)
    if magic != 0x10203040 or size * 1024 != len(disk):
        raise ValueError("unexpected xv6 geometry")

    def directory(ino):
        pos = itable * 1024 + ino * 64
        kind, length, *addrs = struct.unpack_from("<H6xI12I", disk, pos)
        if kind != 1 or length > 12 * 1024 or length % 16:
            raise ValueError("unexpected fixture directory")
        names = {}
        for off in range(0, length, 16):
            block = addrs[off // 1024]
            if not size - blocks <= block < size:
                raise ValueError("bad directory data block")
            child, name = struct.unpack_from("<H14s", disk, block * 1024 + off % 1024)
            if child:
                name = name.split(b"\0")[0]
                if child >= ninodes or name in names:
                    raise ValueError("bad fixture name or inode")
                names[name] = (child, off)
        return names

    root = directory(1)
    readme = root[b"README"][0]
    child = root[b"lookdir"][0]
    entries = directory(child)
    exact, offset = entries[b"abcdefghijklmn"]
    if offset < 1024 or b"aa" in entries:
        raise ValueError("missing directory boundary or deleted alias")
    expected = [(1, readme)] * 6 + [(1, child), (child, exact), (child, entries[b"a"][0]),
                                   (child, 0), (1, readme)]
    verify(out, "rootlookup", expected)
    print(f"xv6 root=1 sub={child} exact={exact} offset={offset}")
    listing = [(0, "-")] * (offset // 16 + 1)
    for name, (ino, pos) in entries.items():
        listing[pos // 16] = (ino, name.decode())
    return listing


def verify(out, label, expected):
    serial = (out / "kernel-lookup.log").read_text()
    serial = serial.partition("listing begin")[0]
    # Later mount paths also traverse the xv6 root, after further service restarts.
    if label == "rootlookup":
        before, verdict, _ = serial.partition("rootlookup PASS")
        serial = before + verdict
    replies = [tuple(map(int, line.split()[2:])) for line in serial.splitlines()
               if line.startswith(f"{label} reply ")]
    if "lookup denied" in serial or f"{label} PASS" not in serial.splitlines():
        raise ValueError("missing guest verdict or kernel fallback observed")

    def check(rows):
        if len(rows) != len(expected):
            raise ValueError("wrong reply count")
        old, new = rows[0][1], rows[1][1]
        if old == new or min(old, new) <= 0:
            raise ValueError("no replacement")
        seen = set()
        for i, (step, pid, token, parent, result) in enumerate(rows):
            if (step != i + 1 or pid != (new if i else old) or token in seen or
                    not 1 << 63 <= token < 1 << 64 or (parent, result) != expected[i]):
                raise ValueError(f"bad lookup at step {i + 1}")
            seen.add(token)

    check(replies)
    # Prove that every recorded result and parent contributes to the verdict.
    mutations = [replies[:-1]]
    for i, row in enumerate(replies):
        for field in (3, 4):
            changed = list(row)
            changed[field] += 1
            mutations.append(replies[:i] + [tuple(changed)] + replies[i+1:])
    for field in (1, 2):
        changed = list(replies[1])
        changed[field] = replies[0][field]
        mutations.append([replies[0], tuple(changed), *replies[2:]])
    for rows in mutations:
        try:
            check(rows)
        except ValueError:
            continue
        raise ValueError("accepted corrupted lookup evidence")
    print(f"{label} PASS: {len(replies)} replies, {len(mutations)} mutations rejected")


def audit_listing(out, directories):
    expected = []
    for i, entries in enumerate(directories):
        expected.extend(f"slot {i} {j} {ino} {name}" for j, (ino, name) in enumerate(entries))
        expected.append(f"slots {i} {len(entries)}")
    for kernel in ("kernel", "kernel-lookup"):
        serial = (out / f"{kernel}.log").read_text().splitlines()
        if [l for l in serial if l.startswith(("slot ", "slots "))] != expected or \
           serial.count("listing PASS") != 1:
            raise ValueError(f"{kernel}: directory bytes disagree with disks")
    rows = [tuple(map(int, l.split()[2:])) for l in serial if l.startswith("list reply ")]
    if len({r[2] for r in rows}) != 1 or len({r[4] for r in rows}) != len(rows):
        raise ValueError("wrong app or reused token")
    prior = None
    for dev in (1, 2, 3):
        # The first attempt loses the reply, the second corrupts the device.
        spans = [(0, 16)] * 2
        for i in ([dev - 1] if dev < 3 else [2, 3]):
            n = len(directories[i])
            if dev == 1:
                spans += [(0, 7), (7, 9)] + [(j * 16, 16) for j in range(1, n)]
            else:
                spans += [(j * 16, 16) for j in range(n)] + [(n * 16, 16)] * 2
        batch, rows = rows[:len(spans)], rows[len(spans):]
        if len(batch) != len(spans) or batch[0][3] == batch[1][3] or \
           (prior is not None and batch[0][3] != prior):
            raise ValueError(f"missing directory service replacement for {dev}")
        prior = batch[1][3]
        for j, ((volume, seq, app, fs, token, off, size), span) in enumerate(zip(batch, spans), 1):
            if (volume, seq, off, size) != (dev, j, *span) or app == fs or min(app, fs) <= 0 or \
               not 1 << 63 <= token < 1 << 64 or (j > 1 and fs != prior):
                raise ValueError(f"invalid directory reply {dev}/{j}")
    if rows:
        raise ValueError("unexpected trailing directory replies")
    print(f"listing PASS: {sum(map(len, directories))} entries, three replacements, identical reads")


if __name__ == "__main__":
    out = Path(sys.argv[1])
    audit_listing(out, [audit_root(out), audit(out), *audit_fat(out)])
    serial = (out / "kernel-lookup.log").read_text()
    if "$ lookup confirm\n" in serial:  # archives before CHECK_NAME lack this guest
        from run import audit_confirm
        audit_confirm(serial.splitlines())
