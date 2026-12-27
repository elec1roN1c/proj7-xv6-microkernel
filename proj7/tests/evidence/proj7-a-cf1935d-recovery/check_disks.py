"""Read six post-reboot xv6 images. Usage: python3 check_disks.py RESULTS_ROOT"""

import csv
from pathlib import Path
import struct
import sys


def read_fixture(disk):
    block_size = 1024
    disk.seek(block_size)
    magic, nblocks, _, ninodes, _, _, inodestart, _ = struct.unpack("<8I", disk.read(32))
    if magic != 0x10203040:
        raise ValueError("invalid xv6 superblock")

    def contents(inum, expected_type):
        if not 0 < inum < ninodes:
            raise ValueError(f"invalid inode {inum}")
        disk.seek(inodestart * block_size + inum * 64)
        kind, _, _, _, size, *blocks = struct.unpack("<4HI13I", disk.read(64))
        count = (size + block_size - 1) // block_size
        if kind != expected_type or not 0 < count <= 12:
            raise ValueError(f"unexpected type or size in fixture inode {inum}")
        data = bytearray()
        for block in blocks[:count]:
            if not 0 < block < nblocks:
                raise ValueError(f"invalid data block {block}")
            disk.seek(block * block_size)
            data.extend(disk.read(block_size))
        return bytes(data[:size])

    entries = {name.rstrip(b"\0"): inum for inum, name in
               struct.iter_unpack("<H14s", contents(1, 1)) if inum}
    data = contents(entries[b"b-data"], 2)
    receipts = contents(entries[b"b-receipt"], 2)
    first, second = struct.iter_unpack("<QQQq", receipts)
    return data, first, second


def main(root):
    rows = []
    for arch in ("riscv", "loongarch"):
        for mode in ("before", "commit", "ack"):
            image = root / arch / mode / "disk.img"
            with image.open("rb") as disk:
                data, first, second = read_fixture(disk)
            key = first[0] >> 32
            before = mode == "before"
            expected_data = b"head!" if before else b"headtail!"
            expected_first = ((key << 32) + (1 if before else 2), 0 if before else 4, 4, 4)
            expected_second = ((key << 32) + 3, len(expected_data) - 1, 1, 1)
            if key == 0 or (data, first, second) != (expected_data, expected_first, expected_second):
                raise ValueError(f"{image}: unexpected data or receipts: {data!r}, {first}, {second}")
            rows.append((arch, mode, data.decode("ascii"), key, *first, *second))
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("arch", "mode", "data", "key", "slot0_id", "slot0_offset",
                     "slot0_length", "slot0_result", "slot1_id", "slot1_offset",
                     "slot1_length", "slot1_result"))
    writer.writerows(rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
