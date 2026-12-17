"""Replay the test-only pre-injection replies against both exact disk fixtures."""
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


def verify(out, label, expected):
    serial = (out / "kernel-lookup.log").read_text()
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


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
    audit_fat(Path(sys.argv[1]))
