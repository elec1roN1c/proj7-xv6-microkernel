"""Check the root file, its receipt and the journal in an Issue #4 QEMU run."""

import argparse
from pathlib import Path
import re
import struct

BLOCK = 1024
RECEIPT_OFFSET = 64
RECEIPT = struct.Struct("<IIQIIIi")
MAGIC = 0x31525746


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_block(disk, number):
    disk.seek(number * BLOCK)
    data = disk.read(BLOCK)
    require(len(data) == BLOCK, f"short block {number}")
    return data


def check_disk(image, inode, data, receipt, check_journal=False):
    with image.open("rb") as disk:
        superblock = read_block(disk, 1)
        magic, size, _, ninodes, _, logstart, inodestart, bmapstart = struct.unpack_from(
            "<8I", superblock
        )
        require(magic == 0x10203040 and 0 < inode < ninodes, f"{image}: invalid root inode")
        inode_block = inodestart + inode // 16
        raw_inode = read_block(disk, inode_block)
        kind, _, _, _, length, data_block = struct.unpack_from("<4hII", raw_inode, inode % 16 * 64)
        require(kind == 2 and length == len(data), f"{image}: unexpected type/size {kind}/{length}")
        require(bmapstart < data_block < size, f"{image}: bad file block {data_block}")
        raw_data = read_block(disk, data_block)
        require(raw_data[:length] == data, f"{image}: expected {data!r}")
        actual = RECEIPT.unpack_from(superblock, RECEIPT_OFFSET)
        require(actual == receipt, f"{image}: receipt {actual}, expected {receipt}")
        header = read_block(disk, logstart)
        count, = struct.unpack_from("<I", header)
        require(count == 0, f"{image}: commit still pending")
        if check_journal:
            # After installation, xv6 clears the count and leaves the slot list
            # and logged copies intact. The parked WRITE cannot have run ACK yet.
            destinations = struct.unpack_from("<3I", header, 4)
            expected = {1: superblock, inode_block: raw_inode, data_block: raw_data}
            require(set(destinations) == expected.keys(), f"{image}: log destinations {destinations}")
            for i, block in enumerate(destinations):
                require(read_block(disk, logstart + i + 1) == expected[block],
                        f"{image}: logged copy for block {block} differs")
        print(f"{image.name}: data={data.decode()} receipt={actual} log_count={count}")


def audit(case, window):
    log = (case / "run.log").read_text()
    cut_kind = {"before": "cut-before", "commit": "cut", "ack": "cut-ack"}[window]
    # Earlier archives predate token logging. A new trace must carry both
    # tokens, so a single missing field never falls back to the old format.
    suffix = r" token=(\d+)" if " token=" in log else ""
    # Older recordings sent zero. A new recording must carry the same
    # fstat identity on the original receive, a pre-commit cut and the alias.
    origins = re.findall(r"^fswtrace: recv fs=\d+ app=\d+ op=17922 id=\d+ off=4 len=4 result=(\d+)\b", log, re.M)
    require(len(origins) == 1, f"{case}: expected one original WRITE")
    arg = int(origins[0])
    op, result = (17924 if window == "ack" else 17922), (arg if window == "before" else 4)
    matches = re.findall(rf"^fswtrace: {cut_kind} fs=(\d+) app=(\d+) op={op} id=(\d+) off=4 len=4 result={result}{suffix}$",
                         log, re.M)
    require(len(matches) == 1, f"{case}: expected one cut")
    old, app, original, *cut_token = map(int, matches[0])
    begin = re.search(rf"^fswcheck: begin pid={app} fs={old} ino=(\d+)$", log, re.M)
    require(begin is not None, f"{case}: missing fixture inode")
    inode = int(begin[1])
    require(arg in (0, inode), f"{case}: wrong WRITE inode")
    offset = 4 if window == "before" else 8
    aliases = re.findall(rf"^fswtrace: recv fs=(\d+) app={app} op=17922 id=(\d+) off={offset} len=1 result={arg}{suffix}$",
                         log, re.M)
    require(len(aliases) == 1, f"{case}: expected one alias WRITE")
    new, alias, *alias_token = map(int, aliases[0])
    if suffix:
        require(1 << 63 <= cut_token[0] < alias_token[0] < 1 << 64, f"{case}: invalid IPC tokens")
    require(new != old and alias > original and alias >> 32 == original >> 32,
            f"{case}: unexpected generation or request ID")
    print(f"{window}: ino={inode} old_pid={old} new_pid={new} original={original} alias={alias}")
    if window == "before":
        check_disk(case / "at-window.img", inode, b"head", (0,) * 7)
        final = b"head!"
    else:
        state = 1 if window == "commit" else 2
        check_disk(case / "at-window.img", inode, b"headtail",
                   (MAGIC, state, original, inode, 4, 4, 4), check_journal=window == "commit")
        final = b"headtail!"
    check_disk(case / "disk.img", inode, final, (MAGIC, 2, alias, inode, offset, 1, 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("window", choices=("before", "commit", "ack"))
    args = parser.parse_args()
    audit(args.case, args.window)
