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
from fs_write_trace import ACK, STATUS, WRITE, check_read_isolation, check_restart, check_service_status, check_trace, one, parse, require


def check_guest_result(raw, stage, serial):
    output = raw.decode().replace("\r", "")
    if "fswcheck: FAIL" in output or output.splitlines().count(f"fswcheck: {stage} PASS") != 1:
        raise ValueError(f"{stage} failed; see {serial}")
    return output


def run_with_snapshot(guest, disk, arch, normal, stage, probe_read=False, command="run"):
    snapshot = disk.parent / "at-window.img"
    start = len(guest.output)
    guest.proc.stdin.write(f"fswcheck {command}\n".encode())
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
    # Keep the original caller parked. A bad or hung recovery cannot obscure
    # whether this snapshot already recovers the bytes claimed by the service.
    replay_disk = disk.parent / "window-reboot.img"
    shutil.copyfile(snapshot, replay_disk)
    with Guest(arch, normal, replay_disk, disk.parent / f"{stage}.log", cpus=3) as replay:
        replay.wait_for(b"\n$ ")
        raw = replay.shell(f"fswcheck {stage}")
        check_guest_result(raw, stage, replay.serial)
    guest.proc.stdin.write(b"go\n")
    guest.proc.stdin.flush()
    guest.wait_for(b"\n$ ", start)
    raw = bytes(guest.output[start:])
    if probe_read:
        check_read_isolation(raw.decode().replace("\r", ""), nonces)
    return raw


def exercise(arch, kernel, normal, fixture, out, at_window=None, probe_read=False, before=False):
    out.mkdir()
    disk = out / "disk.img"
    shutil.copyfile(fixture, disk)
    for stage, image in (("run", kernel), ("check", normal)):
        with Guest(arch, image, disk, out / f"{stage}.log", cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            if stage == "run" and at_window:
                raw = run_with_snapshot(guest, disk, arch, normal, at_window, probe_read,
                                        "run-before" if before else "run")
            else:
                raw = guest.shell(f"fswcheck {stage}{'-before' if before else ''}")
            output = check_guest_result(raw, f"{stage}{'-before' if before else ''}", guest.serial)
            if stage == "run":
                live = output
    return live


def check_extra_window(output, before):
    result = -1 if before else 4
    events, begin, end = parse(output, result)
    app, old, new = begin.fields["pid"], begin.fields["fs"], end.fields["fs"]
    require(old != new, "file service did not switch generations")
    enter = one([e for e in events if e.matches("enter", app=app, fs=old)], "syscall entry")
    leave = one([e for e in events if e.matches("leave", app=app, fs=new, result=result)], "syscall return")
    write = one([e for e in events if enter.line < e.line < leave.line and
                 e.matches("recv", op=WRITE, fs=old, app=app, off=4, len=4)], "tail WRITE")
    rid = write.fields["id"]
    inode = begin.fields["ino"]
    receipt_result = -2 if before else 4
    steps = (
        [("recv", WRITE, old, inode), ("cut-before", WRITE, old, inode),
         ("recv", STATUS, new, 0), ("reply", STATUS, new, -2)]
        if before else
        [("recv", WRITE, old, inode), ("reply", WRITE, old, 4),
         ("recv", ACK, old, 4), ("cut-ack", ACK, old, 4)]
    )
    steps += [("recv", ACK, new, receipt_result), ("reply", ACK, new, receipt_result)]
    messages = [e for e in events if e.fields.get("id") == rid and e.fields.get("op") in (WRITE, STATUS, ACK)]
    require(len(messages) == len(steps), "missing or repeated tail request")
    for event, (kind, op, fs, value) in zip(messages, steps):
        require(event.matches(kind, app=app, op=op, fs=fs, off=4, len=4, result=value),
                f"unexpected tail request event: {event}")
    cut = messages[1 if before else 3]
    restart = check_restart(events, cut, app, old, new)
    require(cut.line < restart.line < messages[-2].line < leave.line < end.line, "incorrect recovery order")
    offset = 4 if before else 8
    alias = one([e for e in events if e.line > end.line and
                 e.matches("recv", op=WRITE, app=app, fs=new, off=offset, len=1, result=inode)], "alias WRITE")
    alias_id = alias.fields["id"]
    require(alias_id > rid and alias_id >> 32 == rid >> 32, "alias did not share the open identity")
    alias_events = [e for e in events if e.fields.get("id") == alias_id and e.fields.get("op") == WRITE]
    require(len(alias_events) == 2 and alias_events[0] == alias and
            alias_events[1].matches("reply", op=WRITE, app=app, fs=new, off=offset, len=1, result=1),
            "alias write did not complete once")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path, help="new directory for disks, serial and build logs")
    parser.add_argument("--candidate", metavar="COMMIT",
                        help="take only the production src/ tree from this local Git revision")
    parser.add_argument("--read-isolation-only", action="store_true",
                        help="test the independent user process while the root-file read reply is held")
    parser.add_argument("--extra-windows", action="store_true", help="also cut before WRITE and before ACK reply")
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
        if args.extra_windows:
            targets += ["kernel/kernel-fswbefore", "kernel/kernel-fswack"]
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
        check_service_status(live)
        print(f"{args.arch}: svcfs reply loss, supervised recovery and ordinary reboot PASS")
        if args.extra_windows:
            for variant, before in (("before", True), ("ack", False)):
                live = exercise(args.arch, src / f"kernel/kernel-fsw{variant}", normal, fixture,
                                out / variant, "at-read" if before else "at-write", before=before)
                check_extra_window(live, before)
                if before:
                    check_service_status(live, -1)
                print(f"{args.arch}: {variant} window and ordinary reboot PASS")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as err:
        sys.exit(f"fswcheck: FAIL: {err}")
