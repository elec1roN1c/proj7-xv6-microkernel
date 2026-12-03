"""Check an ordinary root-file write across a lost reply from the registered svcfs."""

import argparse
import os
from pathlib import Path
from random import SystemRandom
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from fs_write_trace import check_read_isolation, check_trace


def run_with_snapshot(guest, disk, snapshot, probe_read=False):
    start = len(guest.output)
    guest.proc.stdin.write(b"fswcheck run\n")
    guest.proc.stdin.flush()
    guest.wait_for(b"fswsnap: ready\n", start)
    if probe_read:
        nonces = SystemRandom().sample(range(1 << 32), 2)
        (snapshot.parent / "challenges.txt").write_text("".join(f"{n}\n" for n in nonces))
        for nonce in nonces:
            cursor = len(guest.output)
            guest.proc.stdin.write(f"p{nonce:08x}\n".encode())
            guest.proc.stdin.flush()
            match = f" nonce={nonce} count=".encode()
            guest.wait_for(match, cursor)
            guest.wait_for(b"\n", guest.output.index(match, cursor) + len(match))
    # The fixture is parked before the app can append '!'. Stop the other
    # virtual CPUs as well while copying the raw directsync disk.
    guest.proc.send_signal(signal.SIGSTOP)
    try:
        _, status = os.waitpid(guest.proc.pid, os.WUNTRACED)
        if not os.WIFSTOPPED(status):
            raise RuntimeError(f"QEMU exited at the snapshot; see {guest.serial}")
        shutil.copyfile(disk, snapshot)
    finally:
        guest.proc.send_signal(signal.SIGCONT)
    guest.proc.stdin.write(b"go\n")
    guest.proc.stdin.flush()
    guest.wait_for(b"\n$ ", start)
    raw = bytes(guest.output[start:])
    if probe_read:
        check_read_isolation(raw.decode().replace("\r", ""), nonces)
    return raw


def exercise(arch, kernel, normal, fixture, out, at_window=None, probe_read=False):
    out.mkdir()
    disk = out / "disk.img"
    shutil.copyfile(fixture, disk)
    boots = [("run", kernel), ("check", normal)]
    if at_window:
        boots.append((at_window, normal))
    for stage, image in boots:
        if stage == at_window:
            # Boot a writable copy so the original cut-time journal and receipts survive replay.
            disk = out / "window-reboot.img"
            shutil.copyfile(out / "at-window.img", disk)
        with Guest(arch, image, disk, out / f"{stage}.log", cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            if stage == "run" and at_window:
                raw = run_with_snapshot(guest, disk, out / "at-window.img", probe_read)
            else:
                raw = guest.shell(f"fswcheck {stage}")
            output = raw.decode().replace("\r", "")
            if "fswcheck: FAIL" in output or output.splitlines().count(f"fswcheck: {stage} PASS") != 1:
                raise ValueError(f"{stage} failed; see {guest.serial}")
            if stage == "run":
                live = output
    return live


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path, help="new directory for disks, serial and build logs")
    parser.add_argument("--candidate", metavar="COMMIT",
                        help="take only the production src/ tree from this local Git revision")
    parser.add_argument("--read-isolation-only", action="store_true",
                        help="test the independent user process while the root-file read reply is held")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    print(f"Logs: {out}", flush=True)
    with tempfile.TemporaryDirectory(prefix="proj7-fswrite-") as tmp:
        repo = HERE.parents[1]
        src = Path(tmp) / "src"
        if args.candidate is not None:
            sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                           args.candidate + "^{commit}"], cwd=repo, text=True).strip()
            archive = Path(tmp) / "source.tar"
            subprocess.run(["git", "archive", "--output", str(archive), sha, "--", "src"], cwd=repo, check=True)
            with tarfile.open(archive) as files:
                files.extractall(tmp, filter="data")
            (out / "candidate.txt").write_text(sha + "\n")
            print(f"Production src/: {sha}", flush=True)
        else:
            shutil.copytree(repo / "src", src, symlinks=True,
                            ignore=shutil.ignore_patterns("*.img", "*.o", "*.d", "*.sym", "*.asm", ".arch-*"))
        make = ["make", "-C", str(src), "-f", "Makefile", "-f", str(HERE / "fswrite.mk"), f"ARCH={args.arch}"]
        targets = ["kernel/kernel", "kernel/kernel-fswreadtrace", "fs.img"]
        if not args.read_isolation_only:
            targets.append("kernel/kernel-fswtrace")
        with (out / "build.log").open("wb") as log:
            subprocess.run(make + ["clean"], stdout=log, stderr=subprocess.STDOUT, check=True)
            subprocess.run(make + ["-j4"] + targets, stdout=log, stderr=subprocess.STDOUT, check=True)
        normal = src / "kernel/kernel"
        fixture = src / "fs.img"
        if not args.read_isolation_only:
            exercise(args.arch, normal, normal, fixture, out / "ordinary")
            print(f"{args.arch}: ordinary write/dup and same-disk reboot PASS", flush=True)
        exercise(args.arch, src / "kernel/kernel-fswreadtrace", normal, fixture,
                 out / "read-control", "at-read", probe_read=True)
        print(f"{args.arch}: independent user probe answered twice during the held read; "
              "supervised retry, same-disk reboot and cut-time disk check PASS", flush=True)
        if args.read_isolation_only:
            return 0
        live = exercise(args.arch, src / "kernel/kernel-fswtrace", normal, fixture, out / "observed", "at-write")
        if not check_trace(live):
            print(f"{args.arch}: NOT REACHED: svcfs received the fixture read but no tail WRITE")
            return 2
        print(f"{args.arch}: svcfs reply loss, supervised recovery and ordinary reboot PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as err:
        sys.exit(f"fswcheck: FAIL: {err}")
