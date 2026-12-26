"""Verify serviced ext2 or FAT32 in-place overwrite, service exit and cold readback."""
import argparse
import io
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from service.check_ext2_read_route import Ext2Image


def shell(guest, command, expected):
    lines = guest.shell(command).decode().splitlines()
    if expected not in lines or any("ext2overwrite: FAIL" in line for line in lines):
        raise ValueError(f"{command}: expected {expected!r}; see {guest.serial}")
    return lines


def mounted(guest, backend, dev):
    guest.wait_for(b"\n$ ")
    shell(guest, f"mount {backend} /mnt", f"mount: {backend} on /mnt dev {dev}")


def verify_route(lines, mode, dev):
    app, fs, blk, inode = map(int, next(line for line in lines if line.startswith("ext2overwrite: app "))
                          .split()[2::2])
    start = lines.index(f"ext2overwrite: begin {mode}")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("ext2overwrite: write "))
    phase = lines[start + 1:end]
    requests = [line for line in phase if line.startswith("route fs ")]
    if len(requests) != 1:
        raise ValueError("overwrite did not reach SVC_FS exactly once")
    token, = [int(line.split()[2]) for line in phase if line.startswith("route token ")]
    op = 0x460d if dev == 2 else 0x460e
    if requests[0] != f"route fs {fs} {app} {op} {inode} {mode} 4" or not 1 << 63 <= token < 1 << 64:
        raise ValueError(f"unexpected service request: {requests[0]}")
    target, = [int(line.split()[2]) for line in phase
               if line.startswith("ext2overwrite: target ") and line.endswith(f" token {token}")]
    block = target if dev == 2 else (2080 + target - 2)//2
    if "map denied" in "\n".join(phase) or not (0 < target < 4096 if dev == 2 else target == inode):
        raise ValueError("kernel pre-mapped or wrong proposed unit")
    if mode >= 3:
        changed = target ^ (1 if mode == 3 else 1 << 32)
        if f"ext2overwrite: changed {changed} token {token}" not in phase:
            raise ValueError("missing altered address")
    writes = [line for line in phase if re.fullmatch(r"route blk \d+ \d+ 2 .*", line)]
    expected = [] if mode in (1, 3, 4) else [f"route blk {fs} {blk} 2 {dev} {block} 1"]
    if writes != expected:
        raise ValueError(f"unexpected block writes: {writes}")
    cut = {1: "before", 2: "after"}.get(mode)
    if cut and f"ext2overwrite: cut {cut} token {token}" not in phase:
        raise ValueError(f"did not observe the {cut} service exit")
    return block


def trial(arch, src, out, mode, observed, backend):
    dev = 2 if backend == "ext2" else 3
    case = out / f"{'observed' if observed else 'ordinary'}-{mode}"
    case.mkdir()
    image = case / "disk.img"
    shutil.copyfile(src / "fs.img", image)
    normal = src / "kernel/kernel"
    with Guest(arch, normal, image, case / "seed.txt", cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        guest.shell("mkdir /mnt")
        mounted(guest, backend, dev)
        shell(guest, f"ext2overwrite seed 0 {dev}", "ext2overwrite: PASS")
    kernel = src / "kernel/kernel-overwrite" if observed else normal
    with Guest(arch, kernel, image, case / "write.txt", cpus=3) as guest:
        mounted(guest, backend, dev)
        lines = shell(guest, f"ext2overwrite write {mode} {dev}", "ext2overwrite: PASS")
        block = verify_route(lines, mode, dev) if observed else "-"
    with Guest(arch, normal, image, case / "cold.txt", cpus=3) as guest:
        mounted(guest, backend, dev)
        shell(guest, f"ext2overwrite cold {mode} {dev}", "ext2overwrite: PASS")
    image.unlink()
    print(f"{arch} {case.name}: PASS, {backend} block {block}", flush=True)


def allocation_race(arch, src, out):
    image = out / "race.img"
    shutil.copyfile(src / "fs.img", image)
    with Guest(arch, src / "kernel/kernel-overwrite", image, out / "race.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        g.shell("mkdir /mnt")
        shell(g, "mount ext2 /mnt", "mount: ext2 on /mnt dev 2")
        lines = shell(g, "ext2overwrite race 0 2", "ext2overwrite: PASS")
    with Guest(arch, src / "kernel/kernel", image, out / "race-cold.log", cpus=3) as g:
        mounted(g, "ext2", 2)
        cold = shell(g, "ext2overwrite racecold 0 2", "ext2overwrite: PASS")
    with image.open("rb") as f:
        f.seek(2000 * 1024)
        part = f.read(4096 * 1024)
    (out / "race.ext2").write_bytes(part)
    stolen, actual = verify_race(part, lines, cold)
    with Guest(arch, src / "kernel/kernel", image, out / "race-remove.log", cpus=3) as g:
        mounted(g, "ext2", 2)
        if b"failed" in g.shell("rm /mnt/race"):
            raise ValueError("directory removal failed")
    with image.open("rb") as f:
        f.seek(2000 * 1024)
        removed = f.read(4096 * 1024)
    (out / "removed.ext2").write_bytes(removed)
    verify_removal(part, removed)
    for name in ("race", "removed"):
        with (out / f"{name}.fsck").open("wb") as log:
            subprocess.run(["e2fsck", "-fn", out / f"{name}.ext2"], stdout=log,
                           stderr=subprocess.STDOUT, check=True)
    image.unlink()
    print(f"{arch} claim race PASS directory={stolen} file={actual} fresh token, post-commit exit, alias append, cold reboot")


def verify_race(part, lines, cold):
    disk = Ext2Image(part)
    attempts = [l for l in lines if l.startswith("claim attempt ")]
    mkdir, = [l for l in lines if l.startswith("claim mkdir ")]
    directory, = [int(l.split()[2]) for l in cold if l.startswith("claim directory ")]
    first, last = attempts
    a, token, ino, stolen = map(int, first.split()[2:])
    b, retry, same, actual = map(int, last.split()[2:])
    replacement, = [l for l in lines if l.startswith("claim replacement ")]
    old, new = map(int, replacement.split()[2:])
    committed = f"claim committed {old} {retry}"
    if (min(old, new) <= 0 or new == old or
            [l for l in lines if l.startswith("claim committed ")] != [committed] or
            not lines.index(last) < lines.index(committed) < lines.index("claim result 7") < lines.index(replacement)):
        raise ValueError("missing post-commit exit on the selected retry")
    writes = [l for l in lines[:lines.index(committed)]
              if l.startswith(f"route blk {old} ") and l.split()[4:6] == ["2", "2"]]
    targets = [int(l.split()[6]) for l in writes]
    if stolen in targets or targets.count(actual) != 1:
        raise ValueError("service wrote the stolen block or duplicated the retry")
    pos = disk.inode_table * disk.block_size + (directory - 1) * disk.inode_size
    if ((a, b) != (1, 2) or not lines.index(first) < lines.index(mkdir) < lines.index(last)
            or not mkdir.endswith(" 0") or ino != same or token == retry
            or min(token, retry) < 1 << 63 or stolen == actual or disk.block_of(ino, 0) != actual
            or struct.unpack_from("<I", part, pos + 40)[0] != stolen):
        raise ValueError("failed to prove allocation collision and fresh retry")
    if part[actual*1024:actual*1024+8] != b"race-ok!":
        raise ValueError("alias append absent from the retried block")
    return stolen, actual


def verify_removal(part, removed):
    kept_dirs, = struct.unpack_from("<H", part, 2048 + 16)
    removed_dirs, = struct.unpack_from("<H", removed, 2048 + 16)
    if kept_dirs != removed_dirs + 1:
        raise ValueError("directory count did not decrease on release")


def first_allocation(arch, src, out):
    image = out / "claim.img"
    shutil.copyfile(src / "fs.img", image)
    with Guest(arch, src / "kernel/kernel-overwrite", image, out / "claim.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        g.shell("mkdir /mnt")
        shell(g, "mount ext2 /mnt", "mount: ext2 on /mnt dev 2")
        lines = shell(g, "ext2overwrite claim 0 2", "ext2overwrite: PASS")
    with image.open("rb") as f:
        f.seek(2000 * 1024)
        part = f.read(4096 * 1024)
    (out / "claim.ext2").write_bytes(part)
    old, new = verify_first(part, lines)
    with Guest(arch, src / "kernel/kernel", image, out / "claim-cold.log", cpus=3) as g:
        mounted(g, "ext2", 2)
        shell(g, "ext2overwrite check 0 2", "ext2overwrite: PASS")
    image.unlink()
    print(f"{arch} first allocation PASS: owner {old}, new {new}, four rejections, reboot")


def verify_first(part, lines):
    disk = Ext2Image(part)
    plans = [tuple(map(int, l.split()[2:])) for l in lines if l.startswith("claim plan ")]
    owner, _, old, _ = plans[0]
    inode, _, new, _ = plans[-1]
    if (old == new or not old or not new or owner == inode or
            disk.block_of(owner, 0) != old or disk.block_of(inode, 0) != new or
            plans != [(owner, 8, old, old), (inode, 1, new, 0), (inode, 2, new, 2),
                      (inode, 3, new, old), (inode, 3, new, old),  # one bounded retry
                      (inode, 4, new, new | (1 << 32)), (inode, 8, new, new)]):
        raise ValueError("first allocation or injected addresses disagree with the image")
    bitmap, = struct.unpack_from("<I", part, 2048)
    for block, data in ((old, b"seedDATA"), (new, b"NEXTDATA")):
        bit = block - 1
        if not part[bitmap * 1024 + bit // 8] & (1 << (bit % 8)):
            raise ValueError("new block is free in the stopped partition")
        if part[block*1024:(block+1)*1024] != data.ljust(1024, b"\0"):
            raise ValueError("bad payload or nonzero padding")
        writes = [l for l in lines if l.startswith("route blk ") and
                  l.split()[4:] == ["2", "2", str(block), "1"]]
        if len(writes) != 1:
            raise ValueError("expected one data-block write per first allocation")
    rejected = lines[lines.index("claim begin"):lines.index("claim rejected")]
    if any(l.startswith("route blk ") and l.split()[4] == "2" for l in rejected):
        raise ValueError("block write during a rejected allocation")
    return old, new


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--backend", choices=("ext2", "fat32"), default="ext2")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    tree = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory(prefix="ext2-overwrite-") as tmp:
        with tarfile.open(fileobj=io.BytesIO(tree)) as archive:
            archive.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/ext2overwrite.c")
        shutil.copyfile(HERE.parent / "backend_route/vfsroute.c", src / "user/vfsroute.c")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "route.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-overwrite", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        if args.backend == "ext2":
            allocation_race(args.arch, src, out)
            first_allocation(args.arch, src, out)
        trial(args.arch, src, out, mode=0, observed=False, backend=args.backend)
        for mode in (0, 1, 2, 3, 4):
            trial(args.arch, src, out, mode, observed=True, backend=args.backend)


if __name__ == "__main__":
    main()
