"""Compare main and B on identical four-byte workloads and inspect the on-disk receipt."""
import argparse
import csv
from pathlib import Path
import struct
import tempfile

from run import build, measure, receipt_bytes


def workload_file(image, inum, clients):
    # The two fixture files are direct children of the xv6 root directory.
    with image.open("rb") as disk:
        disk.seek(1024)
        magic, _, _, _, _, _, inode_start, _ = struct.unpack("<8I", disk.read(32))
        if magic != 0x10203040:
            raise ValueError("unexpected xv6 superblock")
        disk.seek(inode_start * 1024 + 64)  # ROOTINO == 1
        kind, _, _, _, size, *blocks = struct.unpack("<4HI13I", disk.read(64))
        if kind != 1 or not 0 < size <= 12 * 1024:
            raise ValueError("expected a direct-block root directory")
        for block in blocks[:(size + 1023) // 1024]:
            disk.seek(block * 1024)
            for number, name in struct.iter_unpack("<H14s", disk.read(min(size, 1024))):
                name = name.rstrip(b"\0")
                if number == inum and name in (b"wb-a", b"wb-b")[:clients]:
                    return name.decode()
            size -= 1024
    raise ValueError(f"receipt inode {inum} is not a workload file")


def audit(image, raw, variant, clients):
    if receipt_bytes(image) != raw:
        raise ValueError("receipt changed during read-only reboot verification")
    if variant == "main":
        if raw != bytes(32):
            raise ValueError("unexpected receipt on main")
        return ("", 0, 0, 0, 0, 0, 0)
    magic, state, req, ino, off, count, result = struct.unpack("<IIQIIIi", raw)
    words = 256 // clients
    if (magic, state, req & 0xffffffff, off, count, result) != (
            0x31525746, 2, words, 4 * (words - 1), 4, 4) or not req >> 32:
        raise ValueError(f"unexpected final workload receipt: {raw.hex()}")
    return (workload_file(image, ino, clients), state, req, ino, off, count, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--main", required=True)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--main-receipt", action="store_true",
                        help="require the same persistent receipt on both service-enabled builds")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-write-pair-") as tmp:
        work = Path(tmp)
        builds = {}
        for variant, ref in [("main", args.main), ("B", args.candidate)]:
            builds[variant] = build(args.arch, ref, work / variant, out / f"{variant}.build.log")
            if receipt_bytes(builds[variant][2]) != bytes(32):
                raise ValueError("fixture already contains a receipt")
        disk = work / "trial.img"
        with (out / "samples.csv").open("w", newline="") as data:
            writer = csv.writer(data, lineterminator="\n")
            writer.writerow(["arch", "round", "clients", "variant", "sha", "image_sha256",
                             "writes", "bytes", "guest_ticks", "host_ns", "receipt_hex",
                             "file", "state", "request_id", "inum", "offset", "count", "result"])
            for rnd in range(1, 6):
                for clients in ((1, 2) if rnd % 2 else (2, 1)):
                    order = ("main", "B") if (rnd + clients) % 2 == 0 else ("B", "main")
                    if args.arch == "loongarch":
                        order = order[::-1]
                    for variant in order:
                        sha, kernel, fixture, digest = builds[variant]
                        log = out / f"{rnd}-{clients}-{variant}"
                        receipt = log.with_suffix(".receipt")
                        ticks, ns = measure(args.arch, kernel, fixture, disk, log, clients, receipt)
                        raw = receipt.read_bytes()
                        fields = audit(disk, raw, "B" if args.main_receipt else variant, clients)
                        writer.writerow([args.arch, rnd, clients, variant, sha, digest, 256,
                                         1024, ticks, ns, raw.hex(), *fields])
                        data.flush()
                print(f"{args.arch} paired round {rnd}/5 verified", flush=True)


if __name__ == "__main__":
    main()
