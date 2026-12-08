"""Independently replay both clients and check every receipt installed on the root disk."""
import argparse
import csv
import gzip
from pathlib import Path
import struct
import tempfile

from compare import workload_file
from run import build, measure


def receipts(log):
    with log.open("rb") as stream:
        header = stream.read(512)
        magic, version, entries, size = struct.unpack_from("<QQQI", header)
        if (magic, version, size) != (0x6a736677736872, 1, 512):
            raise ValueError("unexpected QEMU blklogwrites format")
        for _ in range(entries):
            sector, sectors, flags, _ = struct.unpack_from("<4Q", stream.read(size))
            if flags & 4:  # discard carries no data
                continue
            payload = stream.read(sectors * size)
            if len(payload) != sectors * size:
                raise ValueError("truncated block write")
            offset = 1088 - sector * size
            if 0 <= offset <= len(payload) - 32:
                yield struct.unpack_from("<IIQIIIi", payload, offset)
        if any(stream.read()):  # the host file may end with zero alignment padding
            raise ValueError("unaccounted block log entries")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-write-receipts-") as tmp:
        work = Path(tmp)
        _, kernel, fixture, _ = build(args.arch, args.candidate, work, out / "build.log")
        disk, log = work / "disk.img", work / "writes.bin"
        log.touch()
        measure(args.arch, kernel, fixture, disk, out / "dual", 2, write_log=log)
        names, keys, events = {}, {}, []
        for magic, state, req, ino, off, count, result in receipts(log):
            key, serial = req >> 32, req & 0xffffffff
            if magic != 0x31525746 or not key or (count, result) != (4, 4):
                raise ValueError("unexpected on-disk receipt")
            if ino not in names:
                names[ino] = workload_file(disk, ino, 2)
            if keys.setdefault(ino, key) != key:
                raise ValueError("open identity changed")
            events.append((names[ino], key, serial, state, off, count, result))
        required = [(serial, state, 4 * (serial - 1), 4, 4)
                    for serial in range(1, 129) for state in (1, 2)]
        for name in ("wb-a", "wb-b"):
            if [e[2:] for e in events if e[0] == name] != required:
                raise ValueError(f"missing, duplicated or out-of-order receipt for {name}")
        if len(set(keys.values())) != 2:
            raise ValueError("expected two distinct open identities")
        with (out / "receipts.csv").open("w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["file", "open_key", "serial", "state", "offset", "count", "result"])
            w.writerows(events)
        (out / "writes.bin.gz").write_bytes(gzip.compress(log.read_bytes(), mtime=0))
        print(f"{args.arch}: {len(events)} receipt updates for 256 four-byte writes, verified")


if __name__ == "__main__":
    main()
