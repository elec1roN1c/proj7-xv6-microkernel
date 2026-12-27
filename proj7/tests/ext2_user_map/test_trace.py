"""Replay an actual output directory and check that missing or wrong evidence fails."""
import hashlib
from pathlib import Path
import sys

from run import check_retry, layout_from_disk


def main(out):
    digest = hashlib.sha256((out / "ext2.img").read_bytes()).hexdigest()
    if digest != (out / "ext2.sha256").read_text().split()[0]:
        raise ValueError("snapshot hash mismatch")
    lines = (out / "cold.txt").read_text().splitlines()
    layout, _ = layout_from_disk(out / "ext2.img")
    _, inode_block, indirect, targets = layout
    check_retry(lines, layout)

    def reject(label, pos, replacement=None):
        broken = lines.copy()
        if replacement is None:
            del broken[pos]
        else:
            broken[pos] = replacement
        try:
            check_retry(broken, layout)
        except ValueError:
            print(f"rejected: {label}")
            return
        raise ValueError(f"incorrectly accepted: {label}")

    for block in (inode_block, indirect, targets[12]):
        pos = next(i for i, l in enumerate(lines) if l.startswith("fetch ") and l.endswith(f" 2 {block}"))
        if block == targets[12]:
            reject("wrong indirect data", pos, lines[pos].rsplit(" ", 1)[0] + f" {targets[11]}")
        else:
            reject("missing inode" if block == inode_block else "missing table", pos)

    start = next(i for i, l in enumerate(lines) if l.startswith("audit recv ") and " 274432 " in l)
    recv = lines[start].split()
    reject("missing logical request", start)
    reject("unexpected kernel mapping", start - 1, "audit map denied 9 15 274432")
    old = next(l.split()[-1] for l in lines if l.startswith("mapread app "))
    for field, value, label in [(2, old, "wrong server"), (5, 2, "old opcode"),
                                (6, 0, "wrong inode"), (7, 5, "relative offset"),
                                (8, 4, "wrong length"), (9, 3, "wrong device")]:
        changed = recv.copy()
        changed[field] = str(value)
        reject(label, start, " ".join(changed))
    token = recv[4]
    for b in targets["double"]:
        reject(f"missing metadata {b}", lines.index(f"audit fetch {token} 2 {b}"))
    data = lines.index(f"audit fetch {token} 2 {targets[268]}")
    reject("missing cold completion", data - 1)
    reject("wrong completion", data - 1, lines[data - 1].rsplit(" ", 1)[0] + f" {targets[267]}")
    reject("wrong data fetch", data, f"audit fetch {token} 2 {targets[267]}")
    reject("missing final short read", data + 1)
    reject("reused token", data + 1, lines[data + 1].replace(lines[data + 1].split()[4], token))
    print("PASS: original trace accepted and all mutations rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
