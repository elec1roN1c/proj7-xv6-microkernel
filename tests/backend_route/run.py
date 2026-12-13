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
        if backend == "xv6" and "READ" not in by_phase["read"][7].split("+"):
            raise ValueError("missing positive FS delivery control")
    return rows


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
                lines = raw.decode().splitlines()
                cuts = [list(map(int, line.split()[2:])) for line in lines if line.startswith("mutation cut ")]
                ops = [0x4607, 0x4607, 0x4608, 0x4608]
                requests = [line for line in lines if line.startswith("route fs ")
                            and int(line.split()[4]) in ops]
                if len(cuts) != 4 or len(requests) != 4 or len({c[1] for c in cuts}) != 4:
                    raise ValueError(f"expected four distinct service exits: {log}")
                for i, (step, pid, op, token, result) in enumerate(cuts):
                    idx = lines.index(requests[i])
                    if ((step, op, result) != (i, ops[i], [-1, 0, -1, 8][i]) or
                            lines[idx-1] != f"route token {token}" or
                            requests[i].split()[2:6:2] != [str(pid), str(op)] or
                            int(requests[i].split()[5]) != dev):
                        raise ValueError(f"incorrect exit or request: {log}")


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
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "route.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-route", "fs.img",
                            *(["kernel/kernel-create-exit"] if args.create_exits else [])],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        with (src / "fs.img").open("rb") as image:
            digest = hashlib.file_digest(image, "sha256").hexdigest()
        (out / "revision.txt").write_text(
            f"candidate={sha}\narch={args.arch}\nfixture_sha256={digest}\n")
        with (out / "routes.csv").open("w", newline="") as table:
            writer = csv.writer(table, lineterminator="\n")
            writer.writerow(FIELDS)
            for backend, dev in [("xv6", 1), ("ext2", 2), ("fat32", 3)]:
                plain = trial(src, out, "kernel", backend, dev, False, work, args.arch)
                traced = trial(src, out, "kernel-route", backend, dev, True, work, args.arch)
                if [r[:4] for r in plain] != [r[:4] for r in traced]:
                    raise ValueError(f"{backend}: observer changed application results")
                seed_trial(src, out, backend, dev, work, args.arch)
                if args.create_exits:
                    seed_trial(src, out, backend, dev, work, args.arch, exits=True)
                    print(f"{backend} CREATE and FIRST_WRITE exits PASS", flush=True)
                writer.writerows(traced)
                table.flush()
                print(f"{sha[:7]} {backend}: ordinary and traced boots verified", flush=True)

    if args.create_exits:
        for check in ("ext2_read", "fat32_read", "overwrite", "create"):
            script = HERE.parent / "service" / f"check_{check}_route.py"
            subprocess.run([sys.executable, script, out], check=True)


if __name__ == "__main__":
    main()
