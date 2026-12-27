"""Observe fresh QEMU runs immediately after setup, forced halt, and recovery.

Run inside the team's build container:
python3 audit.py /source/tests/journal/run.py ARCH /out
The output directory must exist. The ARCH-guest subdirectory must be new.
"""
import csv
import importlib.util
import struct
import sys
from pathlib import Path

NEW = (b"tail\n", b"written\n")
OLD = (b"head\n", b"pending\n")
NAMES = ("b-data", "b-receipt")
BLOCK = 1024


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def inspect(image):
    with image.open("rb") as disk:
        def read(offset, n):
            disk.seek(offset)
            data = disk.read(n)
            check(len(data) == n, "truncated image")
            return data

        magic, limit, _, ninodes, nlog, log, inos, _ = struct.unpack("<8I", read(BLOCK, 32))
        check(magic == 0x10203040 and 0 < log < log + nlog <= limit, "xv6 superblock")

        def inode(number):
            check(0 < number < ninodes, "inode number")
            typ, _, _, _, size, *blocks = struct.unpack("<4HI13I", read(inos * BLOCK + number * 64, 64))
            count = (size + BLOCK - 1) // BLOCK
            check(0 < count <= 12, "fixture must use the direct blocks")
            check(all(0 < b < limit for b in blocks[:count]), "inode block outside root partition")
            return typ, blocks[0], b"".join(read(b * BLOCK, BLOCK) for b in blocks[:count])[:size]

        typ, _, directory = inode(1)
        check(typ == 1, "ROOTINO")
        entries = {name.partition(b"\0")[0].decode(): number
                   for number, name in struct.iter_unpack("<H14s", directory) if number}
        files = [inode(entries[name]) for name in NAMES]
        check(all(record[0] == 2 for record in files), "fixture must be regular files")
        h = read(log * BLOCK, BLOCK)
        n, = struct.unpack_from("<I", h)
        check(n < nlog, "journal count")
        destinations = list(struct.unpack_from(f"<{n}I", h, 4))
        check(all(0 < b < limit for b in destinations), "journal destination")
        payload = [read((log + 1 + slot) * BLOCK, BLOCK) for slot in range(nlog - 1)]
        staged = [[i for i, data in enumerate(payload) if data.startswith(value)] for value in NEW]
        return [record[1] for record in files], tuple(record[2] for record in files), destinations, staged


def main():
    runner, arch, out = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve()
    spec = importlib.util.spec_from_file_location("b_journal", runner)
    upstream = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(upstream)
    original_exit = upstream.Guest.__exit__
    snapshots = {}
    out.mkdir(parents=True, exist_ok=True)
    with (out / f"{arch}.tsv").open("x", newline="") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(("arch","mode","stage","data_block","receipt_block","data","receipt",
                         "header_dst","tail_slots","written_slots"))
        def observe(guest, *args):
            result = original_exit(guest, *args)
            if args[0] is not None:
                return result
            mode, stage = guest.serial.parent.name, guest.serial.stem
            homes, values, dst, staged = inspect(guest.serial.with_name("disk.img"))
            snapshots[mode, stage] = homes, values, dst, staged
            writer.writerow((arch,mode,stage,*homes,*(v.decode().rstrip("\n") for v in values),
                             ",".join(map(str,dst)),*(",".join(map(str,x)) for x in staged)))
            file.flush()
            expected = OLD
            if stage == "recover" and mode == "after":
                expected = NEW
            if mode == "split" and stage != "setup":
                expected = (NEW[0], OLD[1])
            check(values == expected, f"{mode}/{stage}: home file contents")
            check(len(set(homes)) == 2 and homes == snapshots[mode,"setup"][0], "stable distinct home blocks")
            if stage == "setup":
                check(not dst and not any(staged), f"{mode}: logged markers must be absent on setup")
            elif stage == "cut" and mode == "after":
                for home, slots in zip(homes, staged):
                    check(dst.count(home) == 1, "home block must occur exactly once in committed header")
                    check(dst.index(home) in slots, "header entry's own slot must contain corresponding data")
            else:
                check(not dst, f"{mode}/{stage}: log header must be empty")
                if stage == "cut":
                    check(all(staged) if mode == "before" else bool(staged[1]), "new log payload missing")
            return result
        upstream.Guest.__exit__ = observe
        sys.argv = [str(runner), arch, str(out / f"{arch}-guest")]
        upstream.main()
        check(len(snapshots) == 9, "must capture three stages for all three windows")
        print(f"independent: PASS {arch} 9/9 QEMU-stop snapshots")


if __name__ == "__main__":
    main()
