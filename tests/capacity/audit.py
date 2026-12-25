"""Check stopped volumes independently of the guest and its free-space counters."""
from pathlib import Path
import re
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from service.audit_root_write import require
from service.fat_snapshot import FatImage
from stream_write.audit import root_file, ext_file, fat_file


def free_bits(data, block, bits):
    mask = data[block*1024:(block+1)*1024]
    return sum(not (mask[i//8] & (1 << (i%8))) for i in range(bits))


def expected(dev, grown):
    unit = 512 if dev == 3 else 1024
    data = b"".join(struct.pack("<I", i) + bytes([(17*dev + i) & 255]) * (unit-4)
                    for i in range((0, 12, 268, 1)[dev]))
    return data + (b"Y" if grown else b"")


def audit(out):
    previous = None
    for phase in ("prepare", "reject", "resume", "cold"):
        grown = phase in ("resume", "cold")
        log = (out/f"{phase}.log").read_text()
        require("FAIL" not in log and "panic:" not in log and
                all(log.count(f"capacity {dev} {phase} PASS\n") == 1 for dev in (1, 2, 3)), phase)
        root = (out/f"{phase}.xv6").read_bytes()
        path = out/f"{phase}.ext2"
        ext = path.read_bytes()
        fat = FatImage(out/f"{phase}.fat.gz")
        blocks, = struct.unpack_from("<I", root, 1028)
        bitmap, = struct.unpack_from("<I", root, 1052)
        xfree = free_bits(root, bitmap, blocks)
        bmap, = struct.unpack_from("<I", ext, 2048)
        efree = free_bits(ext, bmap, 4095)
        require(efree == struct.unpack_from("<I", ext, 1036)[0] ==
                struct.unpack_from("<H", ext, 2060)[0], "ext2 counters")
        subprocess.run(["e2fsck", "-fn", path], check=True)
        count = (len(fat.data) - fat.start) // 512
        table = fat.data[fat.fat:fat.fat + 1024*512]
        require(fat.data[fat.fat + len(table):fat.start] == table, "FAT copies disagree")
        links = struct.unpack_from(f"<{count}I", table, 8)
        require(fat.first(b"FILLER  BIN") == 5 and links[3:-3] == tuple(range(6, count)) and
                links[-3] >= 0x0ffffff8, "preallocated FAT chain changed")
        free = (xfree, efree, links.count(0))
        require(free == ((0, 0, 0) if grown else (1, 1, 0)), f"{phase}: {free}")
        for dev, (_, data, _) in enumerate((root_file(root, "edge"), ext_file(path, "edge"),
                                            fat_file(fat, "edge")), 1):
            require(data == expected(dev, grown), f"{phase}: bytes {dev}")
        # Compare all three complete partitions. The failed allocation and
        # the final read-only boot must leave no persistent change.
        current = root, ext, fat.data
        if phase in ("reject", "cold"):
            for dev, (old, new) in enumerate(zip(previous, current), 1):
                require(old == new, f"{phase}: changed volume {dev}")
        previous = current
        print(f"{phase}: free={free}, 3 contents PASS")


def audit_inodes(out):
    before = None
    for phase in ("fillids", "rejectids", "reuseids", "coldids"):
        log = (out / f"{phase}.log").read_text()
        require(all(x not in log for x in ("FAIL", "panic:", "kerneltrap")), phase)
        for dev in (1, 2):
            count = log.count(f"capacity {dev} {phase} PASS\n")
            require(count > 0 if phase == "fillids" else count == 1, (phase, dev))
        root = (out / f"{phase}.xv6").read_bytes()
        path = out / f"{phase}.ext2"
        ext = path.read_bytes()
        ninodes, _, _, itable, bitmap = struct.unpack_from("<5I", root, 1036)
        require(ninodes == 200 and all(struct.unpack_from("<H", root, itable*1024+i*64)[0]
                                     for i in range(1, ninodes)), "xv6 inode holes")
        count, = struct.unpack_from("<I", ext, 1024)
        bmap, imap = struct.unpack_from("<II", ext, 2048)
        require(count == 1024 and free_bits(ext, imap, count) ==
                struct.unpack_from("<I", ext, 1040)[0] ==
                struct.unpack_from("<H", ext, 2062)[0] == 0, "ext2 inode holes")
        free = (free_bits(root, bitmap, 2000), free_bits(ext, bmap, 4095))
        require(min(free) > 0, "out of data blocks")
        subprocess.run(["e2fsck", "-fn", path], check=True)
        reused = phase in ("reuseids", "coldids")
        pins = root_file(root, "pinned"), ext_file(path, "pinned")
        name = "moved" if reused else "i0000"
        slots = root_file(root, name), ext_file(path, name)
        ids = [(p[0], s[0]) for p, s in zip(pins, slots)]
        for pin, slot in zip(pins, slots):
            require(pin[0] != slot[0] and pin[1] == (b"refill" if reused else b"intact") and
                    slot[1] == (b"again" if reused else b""), phase)
        if phase == "fillids":
            expected = ids
            filled = [int(x) for x in re.findall(r"^ids filled (\d+)$", log, re.M)]
            require(len(filled) == 2 and 0 < filled[0] < 200 and filled[1] == 1009, filled)
        require(ids == expected, "unexpected inode change")
        if phase in ("rejectids", "coldids"):
            require(before == (root, ext), f"{phase} changed volume")
        before = root, ext
        print(phase, "inode maps full, free data blocks", free, "pinned and recycled", ids)


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    if (folder / "fillids.log").is_file():
        audit_inodes(folder)
    else:
        audit(folder)
