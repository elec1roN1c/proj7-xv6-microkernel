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

    start = next(i for i, l in enumerate(lines) if l.startswith("audit map ") and " 274432 " in l)
    recv = lines[start + 1].split()
    reject("missing 274432 mapping", start)
    reject("early mapping", start, lines[start].replace(" 274432 ", " 274429 "))
    reject("missing op 2", start + 1)
    old = next(l.split()[-1] for l in lines if l.startswith("mapread app "))
    for field, value, label in [(2, old, "wrong server"),
                                (5, 4, "wrong opcode"), (6, targets[267], "wrong block"),
                                (7, 5, "wrong offset"), (8, 4, "wrong length")]:
        changed = recv.copy()
        changed[field] = str(value)
        reject(label, start + 1, " ".join(changed))
    reject("missing cold completion", start + 2)
    reject("wrong completed block", start + 2, lines[start + 2].rsplit(" ", 1)[0] + f" {targets[267]}")
    reject("wrong retained fetch", start + 3, lines[start + 3].rsplit(" ", 1)[0] + f" {targets[267]}")
    reject("wrong block in final read", start + 5,
           lines[start + 5].replace(f" 2 {targets[268]} 5 1 0", f" 2 {targets[267]} 5 1 0"))
    reject("missing final short read", start + 5)
    print("PASS: original trace accepted and all mutations rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
