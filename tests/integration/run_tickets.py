"""Exercise application tickets using ordinary kernel/kernel and the public user ABI."""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

from run_two_writers import HERE, INITIAL, Guest, copy_disk, require, send
from run_slots import records, superblock
from release.footprint import loads, load_digest
from ticket_cases import ROOT, Proof, exercise, pair_handoff, cuts, same_inode, malformed

BEFORE = "e5afa351acf58fb78ecb63f2f673886a4b832403"
WIDE = "-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_PAIR_ACK -DPROJ7_FOLD_ACK"


def extract(sha, work):
    with tempfile.TemporaryFile() as tar:
        subprocess.run(["git", "archive", sha, "src"], cwd=HERE.parents[1], stdout=tar, check=True)
        tar.seek(0)
        subprocess.run(["tar", "-xf", "-", "-C", work], stdin=tar, check=True)


def build(arch, sha, out, work, sector):
    """Use only the revision's production sources. Add guests to the disk, not the kernel."""
    extract(sha, work)
    src = work / "src"
    for name in ("left", "right", "fresh"):
        (src / name).write_bytes(INITIAL + b"\n")
    programs = "user/_init user/_sh user/_cat user/_receipt_id left right fresh"
    shutil.copyfile(HERE / "receipt_id.c", src / "user/receipt_id.c")
    if sha != BEFORE:
        for name in ("ticketcheck.c", "twowrite.c"):
            shutil.copyfile(HERE / name, src / "user" / name)
        programs += " user/_ticketcheck user/_twowrite user/_receipt"
    flags = WIDE + (" -DPROJ7_SECTOR_ACK" if sector else "")
    with (out / "build.log").open("wb") as log:
        subprocess.run(["make", "-j4", "ARCH=" + arch, "CPPFLAGS=" + flags, "UPROGS=" + programs,
                        "kernel/kernel", "fs.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    kernel = src / "kernel/kernel"
    (out / "revision").write_text(f"{arch} {sha} {flags}\n{hashlib.sha256(kernel.read_bytes()).hexdigest()}\n")
    (out / "load.sha256").write_text(load_digest(loads(kernel.read_bytes())) + "\n")
    shutil.copyfile(src / "kernel/kernel.sym", out / "normal.sym")
    shutil.copyfile(kernel, work / "normal")
    return work / "normal", src / "fs.img"


def build_probe(arch, work, flags, out):
    """Park only disposable sources. Recovery always uses the saved production ELF."""
    from run_pair import probe
    src = work / "src"
    subprocess.run(["git", "apply", str(HERE / "twowrite.patch")], cwd=work, check=True)
    probe(src / "kernel", True, True, True)
    log = src / "kernel/log.c"
    guard = "else if(log.lh.n != 3 || log.lh.block[1] != 1)"
    text = log.read_text()
    require(text.count(guard) == 1, guard)
    log.write_text(text.replace(guard, """else if(!(log.lh.n == 1 && log.lh.block[0] == 1) &&
          !((log.lh.n == 2 || log.lh.n == 3) && log.lh.block[1] == 1))"""))
    with (out / "probe.log").open("wb") as f:
        subprocess.run(["make", "-j4", "ARCH=" + arch, "CPPFLAGS=" + flags, "kernel/kernel"],
                       cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)


def check_ids(case, before):
    blocks = [(case / (name + ".bin")).read_bytes() for name in ("held", "hidden", "new")]
    for sb, key in zip(blocks, (2, 2, 3)):
        require(sb[128:136] == (bytes(8) if before else struct.pack("<II", key, key ^ 0xffffffff)), case)
    require(blocks[-1] == superblock(case / "disk.img") and
            (case / "old.log").read_text().endswith("$ receipt_id old\nid saved\n\nid done\n$ ") and
            (case / "new.log").read_text().endswith(
                "$ receipt_id new\nid done\n$ cat left right\nab23456789XY\nCCCC456789XY\n$ "), case)
    old, hidden, new = [records(sb)[0] for sb in blocks]
    require(old[1:3] == (2, (2 << 32)+1) and old[4:] == (0, 4, 4), old)
    require(hidden[1:3] == (2, (1 << 32)+2) and hidden[4:] == (1, 1, 1), hidden)
    require(new[:2] == old[:2] and new[3:] == old[3:] and new[2] == ((2 if before else 3) << 32)+1, new)
    print("across boots", old[2], hidden[2], new[2], "collision reproduced" if before else "fresh ID PASS")


def id_cycle(arch, kernel, seed, out, before):
    case = out / "id"
    case.mkdir()
    disk = case / "disk.img"
    copy_disk(seed, disk)
    with Guest(arch, kernel, disk, case / "old.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        send(g, "receipt_id old")
        g.wait_for(b"id saved\n")
        (case / "held.bin").write_bytes(superblock(disk))
        send(g, "")
        g.wait_for(b"id done\n$ ")
    (case / "hidden.bin").write_bytes(superblock(disk))
    with Guest(arch, kernel, disk, case / "new.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        require(g.shell("receipt_id new").endswith(b"id done\n$ "), case)
        require(g.shell("cat left right").endswith(b"ab23456789XY\nCCCC456789XY\n$ "), case)
    (case / "new.bin").write_bytes(superblock(disk))
    check_ids(case, before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--sector-ack", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    sha = args.candidate if args.replay else subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", args.candidate + "^{commit}"],
        text=True, cwd=HERE).strip()
    require(re.fullmatch("[0-9a-f]{40}", sha), sha)
    arch, out = args.arch, args.out.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        kernel = seed = None
        if not args.replay:
            out.mkdir(parents=True)
            kernel, seed = build(arch, sha, out, Path(tmp), args.sector_ack)
            id_cycle(arch, kernel, seed, out, sha == BEFORE)
            with (out / "id/disk.img").open("r+b") as f:
                f.truncate(ROOT)
        else:
            check_ids(out / "id", sha == BEFORE)
        config, digest = (out / "revision").read_text().splitlines()
        flags = WIDE + (" -DPROJ7_SECTOR_ACK" if args.sector_ack else "")
        require(config == f"{arch} {sha} {flags}" and re.fullmatch("[0-9a-f]{64}", digest), config)
        require(re.fullmatch("[0-9a-f]{64}\\n", (out / "load.sha256").read_text()), "loadable bytes")
        symbols = (out / "normal.sym").read_text()
        require(("sys_fs_ticket" in symbols) == (sha != BEFORE) and
                not any(s in symbols for s in ("sys_journal_write_test", "pair_event", "batch_cut")),
                "wrong kernel")
        build_log = (out / "build.log").read_text().splitlines()
        for src in ["kernel/fswrite.c", "kernel/sysfile.c", "user/svcfs.c", "user/svcblock.c"]:
            line, = [x for x in build_log if " -c " in x and x.endswith(" " + src)]
            require(re.findall(r"-DPROJ7_\w+", line) == flags.split(), src)
        if sha != BEFORE:
            p = Proof(arch, out, kernel, args.sector_ack)
            initial = seed or Path("fs.img")
            exercise(p, initial)
            same_inode(p, initial)
            if kernel:
                build_probe(arch, Path(tmp), flags, out)
            work = Path(tmp) if kernel else None
            cuts(p, work)
            malformed(p, Path(tmp))
            pair_handoff(p, work)
            if work:
                # Use the earlier producer and the new seed for a real upgrade.
                old = work / "old"
                old.mkdir()
                extract(BEFORE, old)
                (out / "upgrade").mkdir()
                build_probe(arch, old, flags, out / "upgrade")
                copy_disk(seed, old / "src/fs.img")
                (out / "upgrade/from").write_text(BEFORE + "\n")
            require((out / "upgrade/from").read_text().strip() == BEFORE, "wrong migration source")
            pair_handoff(p, work, upgrade=True)
            require((p.boots, p.count) == (62, 340), (p.boots, p.count))
            print(arch, "boots", p.boots, "commands", p.count, "PASS")


if __name__ == "__main__":
    main()
