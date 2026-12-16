"""Replay an actual output directory and check that missing or wrong evidence fails."""
from pathlib import Path
import sys

from run import check_retry, layout_from_disk


def main(out):
    lines = (out / "cold.txt").read_text().splitlines()
    layout, _ = layout_from_disk(out / "ext2.img")
    _, inode_block, indirect, targets = layout
    check_retry(lines, layout)
    for block in (inode_block, indirect, targets[12]):
        pos = next(i for i, l in enumerate(lines) if l.startswith("fetch ") and l.endswith(f" 2 {block}"))
        broken = lines.copy()
        if block == targets[12]:
            broken[pos] = broken[pos].rsplit(" ", 1)[0] + f" {targets[11]}"
        else:
            del broken[pos]
        try:
            check_retry(broken, layout)
        except ValueError:
            continue
        raise ValueError(f"incorrectly accepted changed evidence for block {block}")
    print("PASS: original trace accepted, missing inode/table and wrong data rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
