"""Replay the test-only pre-injection replies against the exact ext2 fixture."""
import os
from pathlib import Path
import re
import subprocess
import sys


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
    serial = (out / "kernel-lookup.log").read_text()
    replies = [tuple(map(int, line.split()[2:])) for line in serial.splitlines()
               if line.startswith("lookup reply ")]
    if "lookup denied" in serial or "lookup PASS" not in serial:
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
    # Prove that every recorded inode and parent contributes to the verdict.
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
    print(f"lookup PASS: {len(replies)} replies, {len(mutations)} mutations rejected, "
          f"root={root} exact={exact} alias={alias} child={child} target={target}")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
