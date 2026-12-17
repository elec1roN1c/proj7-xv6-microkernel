"""Check app -> SVC_FS -> SVC_BLOCK and EOF in A's cold ext2 route trace.

Old (46e9207) reads send op 2 with a kernel-mapped block.  v1 logical reads
send op 4 with (inum, offset, len, dev); the kernel must not call
ext2_file_read_block inside the migrated range, and the service-selected
block must match the ext2 snapshot from the same cold boot.
"""

import argparse
import csv
import gzip
import struct
from pathlib import Path

MIGRATED_LIMIT = 274432  # NDIRECT + NINDIRECT = 268 blocks of 1024 bytes


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def read_u16(data, off):
    return struct.unpack_from("<H", data, off)[0]


def read_u32(data, off):
    return struct.unpack_from("<I", data, off)[0]


class Ext2Image:
    def __init__(self, data):
        self.data = data
        sb = self.data[1024:2048]
        require(read_u16(sb, 56) == 0xef53, "not an ext2 image")
        self.block_size = 1024 << read_u32(sb, 24)
        self.first_data_block = read_u32(sb, 20)
        self.inode_size = read_u16(sb, 88) or 128
        self.inodes_count = read_u32(sb, 0)
        gd = (self.first_data_block + 1) * self.block_size
        self.inode_table = read_u32(self.data, gd + 8)

    def block_of(self, inum, offset):
        require(1 <= inum <= self.inodes_count, f"bad inode {inum}")
        inode = self.inode_table * self.block_size + (inum - 1) * self.inode_size
        block = self.data[inode:inode + self.inode_size]
        require(read_u16(block, 0) & 0xf000 == 0x8000, f"inode {inum} is not a regular file")
        size = read_u32(block, 4)
        require(offset < size, f"offset {offset} beyond size {size}")
        index = offset // self.block_size
        addrs = struct.unpack_from("<15I", block, 40)
        if index < 12:
            return addrs[index]
        if index < 12 + 256:
            table = addrs[12]
            require(table != 0, "missing indirect table")
            entry = table * self.block_size + (index - 12) * 4
            return read_u32(self.data, entry)
        raise SystemExit("offset beyond the supported v1 range")


def old_checks(out, serial, rows):
    body = serial.split("route begin read\n", 1)[1].split("route end ", 1)[0]
    events = [line.split() for line in body.splitlines() if line.startswith(("route fs ", "route blk "))]
    require(len(events) == 2, "unexpected cold ext2 read trace")
    request, completion = events
    read = rows["read"]
    require(request[:5] == ["route", "fs", read["fs_pid"], read["app_pid"], "2"],
            "filesystem service did not receive the app request")
    require(request[6:] == ["0", "8"], "expected one eight-byte read at offset zero")
    require(completion == ["route", "blk", read["fs_pid"], read["blk_pid"], "1", "2", request[5], "1"],
            "successful ext2 block reply must match the block requested by SVC_FS")
    print(f"ext2 cold read: NEXTDATA, EOF 0, EXT2DEV block {request[5]}, "
          f"PID {read['app_pid']} -> {read['fs_pid']} -> {read['blk_pid']}")


def v1_checks(out, serial, rows):
    read = rows["read"]
    body = serial.split("route begin read\n", 1)[1].split("route end ", 1)[0]
    lines = body.splitlines()
    requests = [line.split() for line in lines if line.startswith("route read ")]
    maps = [line.split() for line in lines if line.startswith("route map ")]

    require(requests, "v1 read did not reach the filesystem service")
    require(len(requests) == 1, f"expected one v1 read request, got {len(requests)}")
    req = requests[0]
    require(len(req) == 10 and req[2] == read["fs_pid"] and req[3] == read["app_pid"] and req[4] == "4",
            f"unexpected v1 request: {req}")
    inum, offset, length, dev = int(req[5]), int(req[6]), int(req[7]), req[8]
    require(dev == "2", "v1 read must carry EXT2DEV")
    require(inum > 0 and offset == 0 and length == 8, f"unexpected v1 arguments: {req[5:9]}")
    require(1 << 63 <= int(req[9]) < 1 << 64, "bad token")

    # The kernel must not map blocks for migrated reads.
    for line in maps:
        require(len(line) == 6, f"bad route map line: {line}")
        pid, inum_m, off_m = int(line[2]), int(line[3]), int(line[4])
        require(pid != int(read["app_pid"]) or off_m >= MIGRATED_LIMIT,
                f"kernel mapped ext2 block for migrated read: {line}")

    head = serial.split("route begin read\n", 1)[0]
    require(head.splitlines()[-1] == f"route inode 2 {inum}", "wrong reopened inode")
    receipts = [s.split() for s in lines if s.startswith(("route fs ", "route read "))]
    require(receipts == [["route", "fs", *req[2:8]], req], "mismatched FS delivery")

    image_path = out / "kernel-route-ext2-cold.ext2"
    gz_path = out / "kernel-route-ext2-cold.ext2.gz"
    if image_path.exists():
        data = image_path.read_bytes()
    else:
        require(gz_path.exists(), f"missing ext2 snapshot: {image_path}")
        data = gzip.decompress(gz_path.read_bytes())
    expected = Ext2Image(data).block_of(inum, offset)
    require(expected != 0, "snapshot shows a hole for the read data block")
    completion = ["route", "blk", read["fs_pid"], read["blk_pid"], "1", "2", str(expected), "1"]
    events = [s.split() for s in lines]
    targets = [i for i, event in enumerate(events) if event == completion]
    require(len(targets) == 1 and targets[0] > events.index(req),
            f"missing, early or duplicate target completion: {completion}")
    print(f"ext2 v1 cold read: inode {inum} -> EXT2DEV block {expected}, "
          f"PID {read['app_pid']} -> {read['fs_pid']} -> {read['blk_pid']}, kernel map hits 0")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--old", action="store_true", help="require historical op 2 evidence")
    args = parser.parse_args()
    out = args.out
    with (out / "routes.csv").open(newline="") as source:
        rows = {
            row["phase"]: row
            for row in csv.DictReader(source)
            if row["backend"] == "ext2" and row["boot"] == "cold"
        }
    read, eof = rows["read"], rows["eof"]
    require(read["app_rc"] == "8" and eof["app_rc"] == "0", "ext2 application read or EOF failed")
    require(read["fs_received"] == ("2" if args.old else "4"), "wrong read mode in routes.csv")
    require(not eof["fs_received"], "EOF sent an unnecessary filesystem service request")
    for field in ("block_reads", "block_writes", "block_from_fs", "other_device_io"):
        require(eof[field] == "0", f"EOF performed unexpected block I/O ({field})")

    serial = (out / "kernel-route-ext2-cold.txt").read_text()
    require(serial.count("route begin eof\n") == 1 and "route begin eof\nroute end 0\n" in serial,
            "ext2 serial EOF must contain no requests or block completions")
    if args.old:
        require("route read " not in serial, "wrong read mode in historical serial")
        old_checks(out, serial, rows)
    else:
        v1_checks(out, serial, rows)


if __name__ == "__main__":
    main()
