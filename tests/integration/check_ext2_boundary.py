"""Audit mapread IPC and completions against its stopped ext2 partition."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys


def check(out):
    image = out / "ext2.img"
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    if digest != (out / "ext2.sha256").read_text().split()[0]:
        raise ValueError("wrong disk snapshot")

    def disk(command):
        return subprocess.check_output(["debugfs", "-R", command, image], text=True,
                                       env={**os.environ, "LC_ALL": "C"}, stderr=subprocess.DEVNULL)

    stat = disk("stat /bmap.bin")
    ino = int(re.search(r"Inode: (\d+)", stat)[1])
    inode_block = int(re.search(r"located at block (\d+)", disk("imap /bmap.bin"))[1])
    indirect = int(re.search(r"\(IND\):(\d+)", stat)[1])
    first, hole, gap, last, tail = (int(disk(f"bmap /bmap.bin {i}")) for i in (0, 2, 13, 267, 268))
    if hole or gap or not min(first, last, tail):
        raise ValueError("unexpected fixture layout")

    serial = (out / "cold.txt").read_text()
    body, _ = serial.split("mapread PASS\n")
    app, actual, old = map(int, re.search(r"mapread app (\d+) inode (\d+) fs (\d+)", body).groups())
    new = int(re.search(r"mapread DIRind01 alias 12293 next fs (\d+)", body)[1])
    if actual != ino or old == new:
        raise ValueError("wrong file or missing replacement")
    events = [s.split()[1:] for s in body.splitlines() if s.startswith("audit ")]
    tokens = set()
    meta = [1, 2, inode_block]
    for fs, off, size, block in [(old, 0, 4, first), (old, 4, 1017, first),
                                 (old, 2048, 1024, hole), (new, 13312, 1024, gap),
                                 (new, 274429, 3, last), (new, 274432, 5, tail),
                                 (new, 274437, 1, tail)]:
        if off >= 274432:
            if not events or events.pop(0) != f"map {app} {ino} {off} {tail} 0".split():
                raise ValueError(f"missing or incorrect kernel map at {off}")
            args = [2, tail, off % 1024, size, 0]
            fetches = [tail]
        else:
            args = [4, ino, off, size, 2]
            fetches = meta + ([indirect] if off >= 12288 else []) + ([block] if block else [])
        if not events or events[0][0] != "recv":
            raise ValueError(f"unexpected mapping or missing receipt at {off}")
        server, sender, token, *got = map(int, events.pop(0)[1:])
        if (server, sender, got) != (fs, app, args) or token in tokens or not 1 << 63 <= token < 1 << 64:
            raise ValueError(f"wrong request at {off}")
        tokens.add(token)
        completed = []
        for b in fetches:
            if events and events[0][0] == "io":
                receipt, source, dest, dev, data = map(int, events.pop(0)[1:])
                if (receipt, source, dev, data) != (token, fs, 2, b) or dest <= 0 or dest in (app, fs):
                    raise ValueError(f"unrelated block completion at {off}")
                completed.append(b)
            if not events or events.pop(0) != f"fetch {token} 2 {b}".split():
                raise ValueError(f"wrong metadata or data fetch at {off}")
        if off in (0, 274432) and block not in completed:
            raise ValueError(f"missing cold data completion at {off}")
        if off in (4, 274437) and block in completed:
            raise ValueError(f"missing hot cache hit at {off}")
        print(f"{off}+{size} fs={fs} op={got[0]} fetch={fetches} io={completed}")
    if events:
        raise ValueError(f"extra audit events: {events}")
    print(f"PASS inode={ino} snapshot={digest}")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
