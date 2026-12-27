"""Check cold ELF loading and svcfs replacement during a segment read."""
import argparse
import csv
import io
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

from service.check_ext2_read_route import Ext2Image
from service.fat_snapshot import FatImage, snapshot_fat


def snapshot(disk, path):
    with disk.open("rb") as f:
        f.seek(2000 * 1024)
        data = f.read(4096 * 1024)
    path.write_bytes(data)
    return Ext2Image(data)

PATHS = ["/go", "/mnt/go", "/fat/go"]


def elf_reads(binary):
    data = binary.read_bytes()
    phoff, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    reads = [(0, 64)]
    for i in range(count):
        pos = phoff + i * size
        reads.append((pos, size))
        kind, _, offset, _, _, length = struct.unpack_from("<IIQQQQ", data, pos)
        if kind == 1 and length:
            reads.append((offset, length))
    return reads


def check(raw, path, mode, dev, binary, volume=None):
    lines = raw.decode().splitlines()
    begin, = [s for s in lines if s.startswith("elf begin ")]
    pid = int(begin.split()[2])
    end = f"elf end {pid} {1 if path == '/init' else 2}"
    if begin.split()[3] != path or end not in lines:
        raise ValueError(f"{path}: failed exec")
    events = lines[lines.index(begin)+1:lines.index(end)]
    fs = [tuple(map(int, s.split()[2:])) for s in events if s.startswith("elf fs ")]
    kills = [int(s.split()[2]) for s in events if s.startswith("elf kill ")]
    maps = [tuple(map(int, s.split()[2:])) for s in events if s.startswith("route map ")]
    tokens = [int(s.split()[2]) for s in events if s.startswith("elf token ")]
    if len(tokens) != len(fs) or len(tokens) != len(set(tokens)) or any(not 1 << 63 <= t < 1 << 64 for t in tokens):
        raise ValueError("bad ELF tokens")
    # A path walk precedes the ELF header. Attribute its cold I/O separately.
    names = path.strip("/").split("/")
    if len(fs) <= len(names):
        raise ValueError(f"{path}: missing path or data requests")
    directory, fs = fs[:len(names)], fs[len(names):]
    lookup_blocks = 0
    for i, (name, row) in enumerate(zip(names, directory)):
        parent_dev = dev if i else 1
        word = int.from_bytes(parent_dev.to_bytes(2, "little") + name.encode(), "little")
        op = {1: 8, 2: 6, 3: 7}[parent_dev]
        if (len(row) != 7 or row[:4] != (fs[0][0], pid, op, 2 if i else 1) or
                not (0 < row[4] >> 32 < 1 << 32) or row[5:] != (word, 0)):
            raise ValueError(f"{path}: wrong component {name}: {row}")
    blocks = []
    step = 0
    for line in events:
        if line.startswith("elf fs "):
            step += 1
        elif line.startswith("elf blk "):
            sender, server, device, block = map(int, line.split()[2:])
            if step > len(names):
                blocks.append((sender, server, device, block))
            elif (not step or sender != directory[step-1][0] or server in (pid, sender) or
                  device != (1 if step == 1 else dev)):
                raise ValueError(f"{path}: unrelated path I/O")
            else:
                lookup_blocks += 1
    opcode = {1: 1, 2: 4, 3: 5}[dev]
    if not fs or any(len(r) != 7 or r[1:3] != (pid, opcode) or r[0] == pid or
                     r[6] != (dev if dev != 1 else 0) for r in fs):
        raise ValueError(f"{path}: missing or wrong logical FS delivery")
    if maps:
        raise ValueError(f"{path}: kernel mapped an ELF block")
    servers = {r[0] for r in fs}
    if len(servers) != 1 + int(mode == "RETRY"):
        raise ValueError(f"{path}: unexpected service generations")
    if mode == "RETRY":
        old, = kills
        i = next(i for i, r in enumerate(fs) if r[0] != old)
        if (i == 0 or fs[i-1][1:] != fs[i][1:] or fs[i][5] < 512 or
                any(r[0] == old for r in fs[i:])):
            raise ValueError(f"{path}: request not replayed by replacement")
        fs.pop(i-1)
    elif kills:
        raise ValueError("unexpected injection")
    # Consume each header and PT_LOAD separately. FAT32 may split at a cluster.
    i = total = 0
    for offset, length in elf_reads(binary):
        while length > 0:
            r = fs[i]
            start, n = r[4], r[5]
            unit = 512 if dev == 3 else 1024
            if start != offset or n != min(length, unit - offset % unit):
                raise ValueError(f"{path}: wrong ELF read at {offset}")
            total += n
            offset += n
            length -= n
            i += 1
    if i != len(fs):
        raise ValueError(f"{path}: extra requests")
    if dev == 1:
        block_set = None
    elif dev == 2:
        inode, = {r[3] for r in fs}
        block_set = {volume.block_of(inode, r[4]) for r in fs}
        if 0 in block_set or (mode == "COLD" and block_set != {b[3] for b in blocks}):
            raise ValueError("wrong cold ELF blocks")
        print(f"{path} {mode} inode {inode} data {sorted(block_set)}")
    else:
        first = volume.first(b"GO")
        if {r[3] for r in fs} != {first}:
            raise ValueError("wrong FAT32 first cluster")
        spans = [volume.locate(first, r[4]) for r in fs]
        payload = {b for b, _, _ in spans}
        block_set = payload.union(*(tables for _, _, tables in spans))
        if mode == "COLD" and not payload.issubset({b[3] for b in blocks}):
            raise ValueError("missing cold FAT32 ELF data")

    for sender, server, device, block in blocks:
        if sender not in servers or server in servers | {pid} or device != dev:
            raise ValueError(f"{path}: unrelated block completion")
        if block_set is not None and block not in block_set:
            raise ValueError(f"{path}: unrelated block completion")
    if mode == "COLD" and not blocks:
        raise ValueError(f"{path}: no cold block completion from FS")
    return [path, mode, pid, fs[0][0], fs[-1][0], len(fs), total, len(blocks), len(names), lookup_blocks]


def mount(g, new):
    for name, folder, dev in [("ext2", "/mnt", 2), ("fat32", "/fat", 3)]:
        if new:
            g.shell(f"mkdir {folder}")
        if f"mount: {name} on {folder} dev {dev}\n".encode() not in g.shell(f"mount {name} {folder}"):
            raise ValueError(f"mount {name} failed")


def trial(src, out, arch):
    image = src / "fs.img"
    kernel = src / "kernel/kernel"
    with Guest(arch, kernel, image, out / "prepare.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        mount(g, True)
        for path in PATHS:
            g.shell(f"cat /echo > {path}")
        g.shell("echo bad > /bad")
    rows = []
    for name in ("kernel", "kernel-exec"):
        traced = name == "kernel-exec"
        volume = snapshot(image, out / "elf.ext2") if traced else None
        if traced:
            snapshot_fat(image, out / "elf.fat.gz")
            fat = FatImage(out / "elf.fat.gz")
        with Guest(arch, kernel.with_name(name), image, out / f"{name}.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            if traced:
                rows.append(check(g.output, "/init", "BOOT", 1, src / "user/_init"))
            mount(g, False)
            for mode in (["COLD", "RETRY"] if traced else ["COLD"]):
                for dev, path in enumerate(PATHS, 1):
                    raw = g.shell(f"{path} {mode}")
                    if raw.splitlines()[-2:] != [mode.encode(), b"$ "]:
                        raise ValueError(f"{path}: bad program output")
                    if traced:
                        rows.append(check(raw, path, mode, dev, src / "user/_echo", fat if dev == 3 else volume))
            for path in ("/absent", "/bad"):
                if f"exec {path} failed\n".encode() not in g.shell(path):
                    raise ValueError(f"{path}: expected exec failure")
            g.shell("echo alive > /proof")
            if g.shell("cat /proof").splitlines()[-2:] != [b"alive", b"$ "]:
                raise ValueError("write after failed exec")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    archive = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory(prefix="exec-route-") as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            tree.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "exec.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-exec", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        rows = trial(src, out, args.arch)
        with (out / "routes.csv").open("w", newline="") as table:
            writer = csv.writer(table, lineterminator="\n")
            writer.writerow(["path", "mode", "app", "first_fs", "last_fs", "reads",
                             "elf_bytes", "block_reads", "lookups", "lookup_block_reads"])
            writer.writerows(rows)
        print(f"{sha[:7]} {args.arch} exec route PASS")


if __name__ == "__main__":
    main()
