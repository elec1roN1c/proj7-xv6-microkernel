"""Audit ordinary file operations on fresh xv6, ext2 and FAT32 fixtures."""
import argparse
import csv
import hashlib
import io
from pathlib import Path
import shutil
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

NEW = ["create", "first-write", "close-first", "reopen", "read", "eof",
       "close-read", "open-overwrite", "overwrite", "close-overwrite"]
COLD = ["reopen", "read", "eof", "close-read"]
OPS = {1: "READ", 0x4602: "WRITE", 0x4603: "STATUS", 0x4604: "ACK"}
FIELDS = ["backend", "boot", "phase", "app_rc", "app_pid", "fs_pid", "blk_pid",
          "fs_received", "block_reads", "block_writes", "block_from_fs", "other_device_io"]


def inspect(raw, backend, dev, boot, traced):
    lines = raw.decode().splitlines()
    if lines[-2:] != ["route PASS", "$ "]:
        raise ValueError(f"{backend}/{boot}: guest did not pass")
    actors, = [line for line in lines if line.startswith("route actors ")]
    app, fs, blk = map(int, actors.split()[2:])
    if len({app, fs, blk}) != 3 or min(app, fs, blk) <= 0:
        raise ValueError(f"bad identities: {actors}")
    phase = None
    rows = []
    for line in lines:
        if line.startswith("route begin "):
            if phase is not None:
                raise ValueError("overlapping phases")
            phase = line.split()[-1]
            fs_ops = []
            reads = writes = from_fs = other = 0
        elif line.startswith("route end "):
            if phase is None:
                raise ValueError("unmatched end")
            rows.append([backend, boot, phase, int(line.split()[-1]), app, fs, blk,
                         "+".join(fs_ops), reads, writes, from_fs, other])
            phase = None
        elif phase is not None and line.startswith("route fs "):
            server, sender, op, _, _, _ = map(int, line.split()[2:])
            if (server, sender) != (fs, app):
                raise ValueError(f"unattributed FS request: {line}")
            fs_ops.append(OPS.get(op, str(op)))
        elif phase is not None and line.startswith("route blk "):
            sender, server, op, device, _, ok = map(int, line.split()[2:])
            if sender not in (app, fs) or server != blk or op not in (1, 2) or ok != 1:
                raise ValueError(f"unattributed or failed block completion: {line}")
            if dev == device:
                reads += op == 1
                writes += op == 2
                from_fs += sender == fs
            else:
                other += 1
    expected = NEW if boot == "new" else COLD
    if phase is not None or [r[2] for r in rows] != expected:
        raise ValueError(f"unexpected workload phases: {backend}/{boot}")
    if traced:
        by_phase = {r[2]: r for r in rows}
        if boot == "new" and not by_phase["first-write"][9]:
            raise ValueError("first write has no completed target-device write")
        if boot == "cold" and not sum(r[8] for r in rows):
            raise ValueError("cold run has no completed target-device read")
        lookup = {"xv6": "8", "ext2": "8+6", "fat32": "8+7"}[backend]
        if by_phase["reopen"][7] != lookup:
            raise ValueError(f"missing {backend} directory lookup")
        if boot == "new" and by_phase["open-overwrite"][7] != lookup:
            raise ValueError(f"missing {backend} writable open lookup")
        if backend == "xv6" and "READ" not in by_phase["read"][7].split("+"):
            raise ValueError("missing positive FS delivery control")
    return rows


def lookup_word(dev, name):
    # The generic route trace records args[2]: device plus the first six bytes.
    return int.from_bytes(dev.to_bytes(2, "little") + name[:6], "little")


def check_create_exits(lines, dev, log, disk=None):
    actors, = [line for line in lines if line.startswith("route actors ")]
    app, fs, blk = map(int, actors.split()[2:])
    active = {app, fs, blk}
    if len(active) != 3 or min(active) <= 0:
        raise ValueError(f"invalid initial PIDs: {log}")
    # Skip exec reads before the guest identifies its actors. Each cut must
    # belong to the immediately preceding request and precede its handoff.
    lines = lines[lines.index(actors)+1:]
    created, reopened = [line for line in lines if line.startswith("route inode ")]
    inode = int(created.split()[-1])
    if inode <= 0 or created != f"route inode {dev} {inode}" or reopened != created:
        raise ValueError(f"wrong file after reopen: {log}")
    events = [line for line in lines
              if line.startswith(("route token ", "route fs ", "mutation "))]
    # After the first CREATE exit, open must see a miss. After the last
    # FIRST_WRITE exit it must find the new file via the replacement.
    # Archived v1 traces have no lookup records. New fixtures always pass a disk.
    count = (1 if dev == 1 else 2) if disk is not None else 0
    parents = int(count == 2)  # /rtmnt for each mounted CREATE
    checks = 2 if disk is not None else 0
    if len(events) != 17 + 2 * (count + parents) + checks:
        raise ValueError(f"unexpected mutation or directory request count: {log}")

    def lookup(queries):
        for q in queries:
            parts = events.pop(0).split()
            if len(parts) != 8:
                raise ValueError(f"missing lookup at {q}: {log}")
            epoch, size = divmod(int(parts[6]), 1 << 32)
            parts[6] = str(size)
            if not 0 < epoch < 1 << 32 or " ".join(parts) != f"route fs {fs} {app} {q}":
                raise ValueError(f"wrong lookup or generation at {q}: {log}")
        return epoch

    root = lookup_word(1, b"rt.bin" if dev == 1 else b"rtmnt")
    root_query = f"8 1 1024 {root}"
    tokens = set()
    for i, (op, result) in enumerate(((0x4607, -1), (0x4607, 0), (0x4608, -1), (0x4608, 8))):
        if parents and i < 2:
            lookup([root_query])
        if checks and i < 2:
            directory = 1 if dev == 1 else 2
            size = 0 if dev == 3 else 1024
            epoch = lookup([f"15 {directory} {size} {lookup_word(dev, b'rt.bin')}"])
            if i == 1 and epoch != prior_epoch:
                raise ValueError(f"CREATE precheck generation mismatch: {log}")
        token_line, request, cut, handoff = events[:4]
        del events[:4]
        token = int(token_line.split()[-1])
        new = int(handoff.split()[-1])
        fields = request.split()
        if (token_line != f"route token {token}" or not (1 << 63 <= token < 1 << 64) or token in tokens or
                len(fields) != 8 or fields[:6] != ["route", "fs", str(fs), str(app), str(op), str(dev)] or
                int(fields[6]) <= 0 or int(fields[7]) != (14 if i < 2 else 8) or
                cut != f"mutation cut {i} {fs} {op} {token} {result}" or
                handoff != f"mutation replacement {fs} {new}" or new <= 0 or new in active):
            raise ValueError(f"incorrect request, exit or replacement at step {i}: {log}")
        if i == 0:
            parent = fields[6]
            if checks and int(parent) != directory:
                raise ValueError(f"CREATE parent differs from checked directory: {log}")
        if fields[6] != (parent if i < 2 else str(inode)):
            raise ValueError(f"wrong parent or first-write inode at step {i}: {log}")
        if i == 3:
            writer = fs
            first_write = lines[lines.index(request)+1:lines.index(cut)]
        tokens.add(token)
        active.add(new)
        fs = new
        if count and i in (0, 3):
            queries = [root_query]
            if dev != 1:
                file = lookup_word(dev, b"rt.bin")
                queries.append(f"6 {parent} 1024 {file}" if dev == 2 else f"7 {parent} 0 {file}")
            epoch = lookup(queries)
            if i == 0:
                prior_epoch = epoch
            elif epoch <= prior_epoch:
                raise ValueError(f"stale generation after CREATE: {log}")
    if dev in (2, 3) and disk is not None:
        opcode = 4 if dev == 2 else 5
        if dev == 2:
            snap = snapshot(disk, log.with_suffix(".ext2"))
            block = snap.block_of(inode, 0)
        else:
            path = log.with_suffix(".fat.gz")
            snapshot_fat(disk, path)
            fat = FatImage(path)
            if fat.first(b"RT      BIN") != inode:
                raise ValueError("wrong FAT32 inode after replacement")
            block, _, _ = fat.locate(inode, 0)
        if not block or f"route blk {writer} {blk} 2 {dev} {block} 1" not in first_write:
            raise ValueError("wrong first-write block")
        record, = [s for s in lines if s.startswith("route read ")]
        token = int(record.split()[-1])
        if (not 1 << 63 <= token < 1 << 64 or token in tokens or
                events[-1] != f"route fs {fs} {app} {opcode} {inode} 0 8" or
                record != f"route read {fs} {app} {opcode} {inode} 0 8 {dev} {token}" or
                any(s.startswith(f"route map {app} ") for s in lines)):
            raise ValueError("wrong logical read after replacement")
        print(f"create-exit inode {inode} first write {block} replacement {fs} token {token}")
        return
    read = events[-1].split()
    if len(read) != 8 or read[:5] != ["route", "fs", str(fs), str(app), str(dev)] or read[-1] != "8":
        raise ValueError(f"final read did not reach the replacement service: {log}")
    if dev == 1:
        if read[5:7] != [str(inode), "0"]:
            raise ValueError(f"wrong inode or offset on final read: {log}")
    else:
        # Mounted reads identify a block and a byte offset, not an inode.
        completion = f"route blk {writer} {blk} 2 {dev} {read[5]} 1"
        offsets = ("0",) if dev == 2 else ("0", "512")
        if read[6] not in offsets or completion not in first_write:
            raise ValueError(f"final read does not match a completed first-write block: {log}")


def seed_trial(src, out, backend, dev, work, arch, exits=False):
    # Independent image: reboot before any overwrite can mask a missing first write.
    disk = work / "seed.img"
    shutil.copyfile(src / "fs.img", disk)
    path = "/rt.bin" if dev == 1 else "/rtmnt/rt.bin"
    for boot in ("create-exit" if exits else "seed-only", "seed-cold"):
        kernel = "kernel-create-exit" if boot == "create-exit" else "kernel"
        log = out / f"{'exit' if exits else 'kernel'}-{backend}-{boot}.txt"
        with Guest(arch, src / "kernel" / kernel, disk, log, cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            if dev != 1:
                if boot != "seed-cold":
                    guest.shell("mkdir /rtmnt")
                reply = guest.shell(f"mount {backend} /rtmnt")
                if f"mount: {backend} on /rtmnt dev {dev}\n".encode() not in reply:
                    raise ValueError(f"seed mount failed: {log}")
            raw = guest.shell(f"vfsroute {boot} {path} {dev}")
            if raw.splitlines()[-2:] != [b"route PASS", b"$ "]:
                raise ValueError(f"seed readback failed: {log}")
        if boot == "create-exit":
            check_create_exits(raw.decode().splitlines(), dev, log, disk)


def trial(src, out, kernel, backend, dev, traced, work, arch):
    disk = work / "trial.img"
    shutil.copyfile(src / "fs.img", disk)
    path = "/rt.bin" if dev == 1 else "/rtmnt/rt.bin"
    rows = []
    for boot in ("new", "cold"):
        log = out / f"{kernel}-{backend}-{boot}.txt"
        with Guest(arch, src / "kernel" / kernel, disk, log, cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            if dev != 1:
                if boot == "new":
                    guest.shell("mkdir /rtmnt")
                reply = guest.shell(f"mount {backend} /rtmnt")
                if f"mount: {backend} on /rtmnt dev {dev}\n".encode() not in reply:
                    raise ValueError(f"{backend} mount failed: {log}")
            raw = guest.shell(f"vfsroute {boot} {path} {dev}")
            rows.extend(inspect(raw, backend, dev, boot, traced))
            if backend == "fat32":
                mode = "fat-seed" if boot == "new" else "fat-cross"
                raw = guest.shell(f"vfsroute {mode} {path} {dev}")
                if raw.splitlines()[-2:] != [b"route PASS", b"$ "]:
                    raise ValueError(f"{mode}: guest did not pass: {log}")
        if backend == "fat32" and boot == "new" and traced:
            snapshot_fat(disk, out / "cold.fat.gz")
        if backend == "ext2" and boot == "new":
            snapshot(disk, out / f"{kernel}-ext2-cold.ext2")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--arch", choices=("riscv", "loongarch"), default="riscv")
    parser.add_argument("--create-exits", action="store_true", help="also cut CREATE and FIRST_WRITE")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    archive = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory(prefix="backend-route-") as tmp:
        work = Path(tmp)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
            tree.extractall(work, filter="data")
        src = work / "src"
        shutil.copyfile(HERE / "vfsroute.c", src / "user/vfsroute.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "route.mk"), f"ARCH={args.arch}"]
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "kernel/kernel", "kernel/kernel-route", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        symbols = subprocess.check_output(["readelf", "-Ws", src / "kernel/kernel"], text=True)
        for name in ("ext2_file_read_block", "fat32_file_read_span", "fs_mapped_overwrite"):
            if name in symbols:
                raise ValueError(f"kernel still links {name}")
        (out / "spans.txt").write_text("ext2 block, FAT32 cluster\n")
        with (src / "fs.img").open("rb") as image:
            digest = hashlib.file_digest(image, "sha256").hexdigest()
        (out / "revision.txt").write_text(
            f"candidate={sha}\narch={args.arch}\nfixture_sha256={digest}\n")
        volumes = [("xv6", 1), ("ext2", 2), ("fat32", 3)]
        with (out / "routes.csv").open("w", newline="") as table:
            writer = csv.writer(table, lineterminator="\n")
            writer.writerow(FIELDS)
            for backend, dev in volumes:
                plain = trial(src, out, "kernel", backend, dev, False, work, args.arch)
                traced = trial(src, out, "kernel-route", backend, dev, True, work, args.arch)
                if [r[:4] for r in plain] != [r[:4] for r in traced]:
                    raise ValueError(f"{backend}: observer changed application results")
                seed_trial(src, out, backend, dev, work, args.arch)
                writer.writerows(traced)
                table.flush()
                print(f"{sha[:7]} {backend}: ordinary and traced boots verified", flush=True)

        if not args.create_exits:
            return
        # Preserve the full table and identify missing deliveries even for
        # revisions predating the operation codes used by the fault hook.
        for check in ("ext2_read", "fat32_read", "overwrite", "create"):
            script = HERE.parent / "service" / f"check_{check}_route.py"
            subprocess.run([sys.executable, script, out], check=True)
        with (out / "build.log").open("ab") as log:
            subprocess.run([*make, "kernel/kernel-create-exit"], cwd=src,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        for backend, dev in volumes:
            seed_trial(src, out, backend, dev, work, args.arch, exits=True)
            print(f"{backend} CREATE and FIRST_WRITE exits PASS", flush=True)


if __name__ == "__main__":
    main()
