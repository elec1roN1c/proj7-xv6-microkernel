"""Recheck directory boundaries, device counters and complete stopped partitions."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capacity.audit import free_bits
from service.audit_root_write import require
from service.check_ext2_read_route import Ext2Image, read_u16, read_u32
from service.fat_snapshot import FatImage
from stream_write.audit import root_file


def entries(data):
    return [(raw.rstrip(b"\0"), ino) for ino, raw in struct.iter_unpack("<H14s", data) if ino]


def check_links(names, source, parent, root, count, links, kind):
    expected = [(b".", parent), (b"..", root)] + [
        (f"h{i:013d}".encode(), source) for i in range(count)]
    if kind:
        name, child = names[-1]
        require(name == b"h9999999999999" and (child == source) == (kind == 1), names[-1])
        expected.append(names[-1])
    require(names == expected and links == count + 1 + (kind == 1), (parent, links, len(names)))


def xv6(data, kind):
    parent, buf, blocks = root_file(data, "packed")
    source = root_file(data, "source")[0]
    table = read_u32(data, 1048) * 1024
    names = entries(buf)
    check_links(names, source, parent, 1, 766, read_u16(data, table + source*64 + 6), kind)
    require(len(blocks) == 12 + bool(kind), "xv6 parent size")
    if kind in (2, 3):
        child = names[-1][1]
        pos = table + child*64
        require(read_u16(data, pos) == (2 if kind == 2 else 1), "xv6 child type")
        require(read_u32(data, pos+8) == (0 if kind == 2 else 32), "xv6 child size")
        if kind == 3:
            b = read_u32(data, pos+12)
            require(data[read_u32(data, 1052)*1024 + b//8] & (1 << (b%8)) and
                    b not in (blocks[-1] >> 32, blocks[-1] & 0xffffffff) and
                    entries(data[b*1024:b*1024+32]) == [(b".", child), (b"..", parent)],
                    "xv6 dot entries")
    return free_bits(data, read_u32(data, 1052), 2000)


def ext2(path, data, kind):
    def listing(name):
        raw = subprocess.check_output(["debugfs", "-R", f"ls -p {name}", path],
                                      stderr=subprocess.DEVNULL)
        rows = [s.split(b"/") for s in raw.splitlines() if s.startswith(b"/")]
        return [(row[5], int(row[1])) for row in rows if int(row[1])]

    subprocess.run(["e2fsck", "-fn", path], check=True, stdout=subprocess.DEVNULL)
    files = dict(listing("/"))
    image = Ext2Image(data)
    source = files[b"source"]
    pos = image.inode_table*1024 + (source-1)*image.inode_size
    names = listing("/packed")
    check_links(names, source, files[b"packed"], 2, 503, read_u16(data, pos+26), kind)
    pos = image.inode_table*1024 + (files[b"packed"]-1)*image.inode_size
    require(read_u32(data, pos+4) == 1024*(12 + bool(kind)) and
            bool(read_u32(data, pos+88)) == bool(kind), "ext2 directory growth")
    if kind == 3:
        require(listing("/packed/h9999999999999") ==
                [(b".", names[-1][1]), (b"..", files[b"packed"])], "ext2 dot entries")
    free = free_bits(data, read_u32(data, 2048), 4095)
    require(free == read_u32(data, 1036) == read_u16(data, 2060), "ext2 free counters")
    return free


def fat32(fat, kind):
    def record(c, offset=0):
        pos = fat.start + (c-2)*512 + offset
        name, attr, hi, lo = struct.unpack_from("<11sB8xH4xH", fat.data, pos)
        return name.rstrip(), attr, hi << 16 | lo

    table = fat.data[fat.fat:fat.fat + 1024*512]
    require(table == fat.data[fat.fat+len(table):fat.start], "FAT copies")
    count = (len(fat.data)-fat.start)//512
    links = struct.unpack_from(f"<{count+2}I", table)
    require(fat.first(b"FILLER  BIN") == 21 and links[21:count-1] == tuple(range(22, count))
            and links[count-1] >= 0x0ffffff8, "FAT filler chain")
    parent = fat.first(b"PACKED")
    for i in range(14):
        name, _, c = record(parent, (i+2)*32)
        require(name == f"H{i:04d}".encode() and links[c] >= 0x0ffffff8, name)
    extent = links[parent]
    if kind in (2, 3):
        require(2 <= extent < len(links) and links[extent] >= 0x0ffffff8, "FAT expansion")
        name, attr, child = record(extent)
        require(name == b"NEW" and bool(attr & 16) == (kind == 3) and child != extent and
                links[child] >= 0x0ffffff8, "FAT object")
        if kind == 3:
            require(record(child) == (b".", 16, child) and
                    record(child, 32) == (b"..", 16, parent), "FAT dot entries")
    else:
        require(extent >= 0x0ffffff8 and links[-1] == 0 and
                fat.data[-512:] == b"\x5a"*512, "FAT nonzero free cluster")
    return links[2:].count(0)


def volumes(out, tag):
    return ((out/f"{tag}.xv6").read_bytes(), (out/f"{tag}.ext2").read_bytes(),
            FatImage(out/f"{tag}.fat.gz"))


def compare(left, right):
    return left[0] == right[0], left[1] == right[1], left[2].data == right[2].data


def check_stage(out, tag, volumes, kind):
    free = (xv6(volumes[0], kind), ext2(out/f"{tag}.ext2", volumes[1], kind), fat32(volumes[2], kind))
    require(free == [(1, 1, 1), (0, 1, 1), (0, 1, 0), (10, 0, 0)][kind], (tag, free))
    print(tag, "free", free, "directory and links PASS")


def audit(out, before=False):
    counts = json.loads((out/"counts.json").read_text())
    seed = volumes(out, "seed")
    check_stage(out, "seed", seed, 0)
    for kind in (1, 2, 3):
        for phase in ("deny", "expand", "verify"):
            tag = f"{phase}{kind}"
            log = (out/f"{tag}.log").read_text()
            require(all(x not in log for x in ("FAIL", "panic:", "kerneltrap")), tag)
            writes = []
            for dev in range(1, 3 if kind == 1 else 4):
                require(log.count(f"directory {dev} {kind} {phase} PASS\n") == 1, (tag, dev))
                start, end = counts.pop(f"{tag}-{dev}")
                positive = phase == "expand" or (phase == "deny" and before)
                for key in ("wr_operations", "wr_bytes"):
                    delta = end[key] - start[key]
                    require(delta > 0 if positive else delta == 0, (tag, dev, key, delta))
                writes.append(end["wr_operations"] - start["wr_operations"])
            live = volumes(out, tag)
            if phase == "expand":
                check_stage(out, tag, live, kind)
                expanded = live
            else:
                same = compare(live, seed if phase == "deny" else expanded)
                if phase == "deny" and before:
                    require(same == (False, kind != 3, kind == 1), (tag, same))
                else:
                    require(all(same), (tag, same))
            print(tag, "writes", writes, "PASS")
    require(not counts, "unexpected QMP samples")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--before", action="store_true", help="require the old partial allocations")
    args = ap.parse_args()
    audit(args.out, args.before)
