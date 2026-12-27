"""Bind the variants to one seed, then match policy, fstat and raw directory slots."""
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from namespace.audit import check
from service.check_ext2_read_route import Ext2Image, read_u16, read_u32
from stream_write.audit import root_file, FatImage


def volumes(out, stage, digest=None):
    root = (out / f"{stage}.xv6").read_bytes()
    ext = Ext2Image((out / f"{stage}.ext2").read_bytes())
    fat = FatImage(out / f"{stage}.fat.gz")
    if digest:
        check(hashlib.sha256(root + ext.data + fat.data).hexdigest() == digest, "seed image")
    subprocess.run(["e2fsck", "-fn", out / f"{stage}.ext2"], check=True, stdout=subprocess.DEVNULL)
    box, data, _ = root_file(root, "box")
    table = read_u32(root, 1048) * 1024
    used = {i for i in range(1, read_u32(root, 1036)) if read_u16(root, table + i*64)}
    entries = [(name.rstrip(b"\0"), ino, 16*i) for i, (ino, name) in
               enumerate(struct.iter_unpack("<H14s", data)) if ino]
    yield box, entries, used

    def directory(ino):
        start = ext.inode_table * 1024 + (ino-1) * ext.inode_size
        check(read_u32(ext.data, start+4) == 1024, "ext2 fixture directory")
        base = read_u32(ext.data, start+40) * 1024
        pos = 0
        while pos < 1024:
            obj, skip, size = struct.unpack_from("<IHB", ext.data, base+pos)
            check(skip % 4 == 0 and 8+size <= skip <= 1024-pos, pos)
            if obj:
                yield ext.data[base+pos+8:base+pos+8+size], obj, pos
            pos += skip

    box, = [ino for name, ino, _ in directory(2) if name == b"box"]
    bitmap = read_u32(ext.data, 2048+4) * 1024
    used = {i+1 for i in range(ext.inodes_count) if ext.data[bitmap+i//8] & (1 << (i%8))}
    yield box, list(directory(box)), used

    box = fat.first(b"BOX")
    base = fat.start + (box-2)*512
    entries = []
    for p in range(base, base+512, 32):
        if not fat.data[p]:
            break
        if fat.data[p] != 0xe5:
            ino = read_u16(fat.data, p+20) << 16 | read_u16(fat.data, p+26)
            entries.append((fat.data[p:p+11].rstrip().lower(), ino, p-base))
    table = fat.data[fat.fat:(fat.fat+fat.start)//2]
    check(table == fat.data[fat.fat+len(table):fat.start], "mismatched FATs")
    used = {i for i, (word,) in enumerate(struct.iter_unpack("<I", table)) if word & 0xfffffff}
    yield box, entries, used


def guest(log, dev, mode):
    check(not any(s in log for s in ("FAIL", "panic:", "kerneltrap")), mode)
    row, = re.findall(rf"^policy {mode} {dev} ((?:\d+ ){{6}})PASS$", log, re.M)
    return list(map(int, row.split()))


def audit(out):
    manifest = {}
    for mode in ("default", "slot", "object"):
        rows = (out / f"{mode}.sha256").read_text().splitlines()
        files = {name: digest for digest, name in map(str.split, rows)}
        check(len(files) == len(rows) and {"kernel/fs.o", "kernel/ext2.o", "kernel/fat32.o",
              "kernel/claim.o", "kernel/sysfile.o", "kernel/vfs.o", "live.img"} <= files.keys(), rows)
        if mode == "default":
            manifest = files
            seed = list(volumes(out, "seed", manifest["live.img"]))
            first = {}
        else:
            check(manifest.keys() == files.keys() and
                  {k for k in manifest if manifest[k] != files[k]} ==
                  {"kernel/serviceimages.o", "user/_svcfs.elf"}, mode)
        live = (out / f"{mode}.log").read_text()
        cold = (out / f"{mode}-cold.log").read_text()
        tokens = []
        for dev, (box, rows, used) in enumerate(volumes(out, mode+"-cold"), 1):
            pid, *ids = guest(live, dev, "live")
            before, prior, occupied = seed[dev-1]
            check(guest(cold, dev, "cold")[1:] == ids and ids[0] == box == before, ids)
            _, keep, b, pick, nest = ids
            check(guest((out/"seed.log").read_text(), dev, "seed")[1:] == [box, keep, b, 0, 0], ids)
            check(sorted(name for name, *_ in prior) == [b".", b"..", b"b", b"d", b"f", b"keep"] and
                  dict((n, i) for n, i, _ in prior)[b"keep"] == keep and
                  dict((n, i) for n, i, _ in prior)[b"b"] == b, prior)
            check(len({pick, nest}) == 2 and not occupied & {pick, nest} and
                  used == occupied | {pick, nest}, (dev, used ^ occupied))
            if mode == "default":
                first[dev] = pick, nest
            elif mode == "slot":
                check(first[dev] == (pick, nest), ids)
            else:
                check(pick != first[dev][0] and nest != first[dev][1], ids)
            unit = (16, 12, 32)[dev-1]
            new = [(b"pick", pick), (b"nest", nest)] + ([(b"twin", b)] if dev != 3 else [])
            extra = [(n, i, (2*j+2+2*(mode == "slot"))*unit) for j, (n, i) in enumerate(new)]
            check(sorted(rows) == sorted(prior + extra), (rows, prior, extra))
            choices = [(1 << 31) | keep] + [1 << 63 | pos << 32 | (0 if n == b"twin" else i)
                                            for n, i, pos in extra]
            lines = [s for s in live.splitlines() if s.startswith(f"choice {dev} ")]
            for line, target in zip(lines, choices, strict=True):
                fs, app, token, reads, step, proposed, applied = map(int, line.split()[2:])
                check(fs > 0 and pid == app != fs and reads > 0 and token >> 63 == 1 and
                      step == 1 and target == proposed == applied, line)
                tokens.append(token)
            print(mode, dev, "PASS", extra)
        check(tokens == sorted(set(tokens)), tokens)


if __name__ == "__main__":
    for folder in sys.argv[1:]:
        audit(Path(folder))
