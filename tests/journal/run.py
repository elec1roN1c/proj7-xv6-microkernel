#!/usr/bin/env python3
"""Check both sides of the xv6 journal commit point on fresh disk copies."""

import argparse
import os
from pathlib import Path
import selectors
import shlex
import shutil
import struct
import subprocess
import tempfile
import time

READ_FIXTURE = "cat b-data b-receipt"


class Guest:
    def __init__(self, arch, kernel, image, serial, cpus=1, write_log=None, qmp=None):
        command = [f"qemu-system-{'riscv64' if arch == 'riscv' else 'loongarch64'}",
                   "-machine", "virt", "-kernel", str(kernel), "-smp", str(cpus),
                   "-nographic", "-monitor", "none"]
        if arch == "riscv":
            command += ["-bios", "none", "-m", "128M",
                        "-global", "virtio-mmio.force-legacy=false",
                        "-device", "virtio-blk-device,drive=x0,bus=virtio-mmio-bus.0"]
        else:
            command += ["-m", "1G", "-no-reboot", "-net", "none",
                        "-device", "virtio-blk-pci,drive=x0,disable-legacy=on,vectors=0"]
        drive = f"file={image},if=none,format=raw,id=x0,cache=directsync"
        if write_log is not None:
            drive = (f"driver=blklogwrites,file.driver=raw,file.file.filename={image},"
                     f"log.driver=file,log.filename={write_log},log-super-update-interval=1,"
                     "if=none,id=x0,cache=directsync")
        command += ["-drive", drive]
        if qmp is not None:
            command += ["-qmp", f"unix:{qmp},server=on,wait=off"]
        self.serial = serial
        self.output = bytearray()
        self.log = serial.open("wb")
        self.log.write((shlex.join(command) + "\n").encode())
        try:
            self.proc = subprocess.Popen(command, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        except BaseException:
            self.log.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        # No guest shutdown. At a cut marker the guest is parked in commit().
        if self.proc.poll() is None:
            self.proc.kill()
        output, _ = self.proc.communicate(timeout=5)
        self.log.write(output)
        self.log.close()

    def wait_for(self, marker, start=0):
        deadline = time.monotonic() + 20
        with selectors.DefaultSelector() as selector:
            selector.register(self.proc.stdout, selectors.EVENT_READ)
            while marker not in self.output[start:]:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise RuntimeError(f"timed out waiting for {marker!r}; see {self.serial}")
                chunk = os.read(self.proc.stdout.fileno(), 4096)
                if not chunk:
                    raise RuntimeError(f"QEMU exited before {marker!r}; see {self.serial}")
                self.log.write(chunk)
                self.output.extend(chunk)
                if any(marker in self.output for marker in
                       (b"panic:", b"kerneltrap", b"journalrecover: FAIL")):
                    raise RuntimeError(f"guest failure; see {self.serial}")

    def shell(self, command):
        start = len(self.output)
        self.proc.stdin.write(command.encode() + b"\n")
        self.proc.stdin.flush()
        self.wait_for(b"\n$ ", start)
        return bytes(self.output[start:]).replace(b"\r", b"")


def journal_header(image):
    with image.open("rb") as disk:
        disk.seek(1024)
        magic, _, _, _, log_blocks, log_start, _, _ = struct.unpack("<8I", disk.read(32))
        if magic != 0x10203040:
            raise RuntimeError("expected an xv6 root superblock")
        disk.seek(log_start * 1024)
        count, = struct.unpack("<I", disk.read(4))
        if count >= log_blocks:
            raise RuntimeError(f"invalid xv6 journal block count {count}")
        blocks = struct.unpack(f"<{count}I", disk.read(count * 4))
        disk.seek((log_start + 1) * 1024)
        # An uncommitted header hides staged blocks from recovery. Inspect
        # those slots too so a cut before write_log() cannot pass the test.
        payloads = [disk.read(1024) for _ in range(count or log_blocks - 1)]
    return blocks, payloads


def run_case(arch, normal_kernel, test_kernel, source_image, out, mode):
    case = out / mode
    case.mkdir()
    image = case / "disk.img"
    shutil.copyfile(source_image, image)
    with Guest(arch, normal_kernel, image, case / "setup.log") as guest:
        guest.wait_for(b"\n$ ")
        guest.shell("echo head > b-data")
        guest.shell("echo pending > b-receipt")
        guest.shell(f"echo {mode} > b-window")
        if guest.shell(READ_FIXTURE) != b"cat b-data b-receipt\nhead\npending\n$ ":
            raise RuntimeError(f"{mode}: could not prepare fixture; see {guest.serial}")

    point = "after" if mode == "after" else "before"
    with Guest(arch, test_kernel, image, case / "cut.log") as guest:
        guest.wait_for(f"journal-test: {point} header\n".encode())

    blocks, payloads = journal_header(image)
    if mode == "after":
        with image.open("rb") as disk:
            for old, new in ((b"head\n", b"tail\n"), (b"pending\n", b"written\n")):
                matches = [block for block, payload in zip(blocks, payloads)
                           if payload.startswith(new)]
                if len(matches) != 1:
                    raise RuntimeError(f"{mode}: expected one logged block for {new!r}")
                disk.seek(matches[0] * 1024)
                if disk.read(len(old)) != old:
                    raise RuntimeError(f"{mode}: home block already changed for {new!r}")
    elif blocks:
        raise RuntimeError(f"{mode}: unexpectedly committed journal header {blocks}")
    else:
        staged = (b"tail\n", b"written\n") if mode == "before" else (b"written\n",)
        if any(not any(payload.startswith(data) for payload in payloads) for data in staged):
            raise RuntimeError(f"{mode}: cut before the expected journal data was staged")

    expected = {
        "before": b"head\npending",
        "after": b"tail\nwritten",
        "split": b"tail\npending",
    }[mode]
    with Guest(arch, normal_kernel, image, case / "recover.log") as guest:
        guest.wait_for(b"\n$ ")
        replayed = guest.output.count(b"recovering tail ")
        if replayed != len(blocks):
            raise RuntimeError(f"{mode}: expected {len(blocks)} replay blocks, got {replayed}")
        readback = guest.shell(READ_FIXTURE)
        if readback != READ_FIXTURE.encode() + b"\n" + expected + b"\n$ ":
            raise RuntimeError(f"{mode}: expected {expected!r}, got {readback!r}")
    if journal_header(image)[0]:
        raise RuntimeError(f"{mode}: recovery left a committed header")
    print(f"{arch} {mode}: {expected!r}, replayed {replayed} blocks", flush=True)


def run_service_recovery(arch, test_kernel, normal_kernel, image, out, mode, outcome):
    case = out / mode
    case.mkdir()
    disk = case / "disk.img"
    shutil.copyfile(image, disk)
    with Guest(arch, test_kernel, disk, case / "recovery.log", cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        command = f"journalrecover run {mode}"
        output = guest.shell(command)
        expected = f"{command}\njournalrecover: {outcome}\njournalrecover: PASS\n$ ".encode()
        if output != expected:
            raise RuntimeError(f"{arch}: service recovery failed: {output!r}; see {guest.serial}")
    # The check command only uses ordinary open/read/close and can run without
    # the test syscall, against the unchanged disk from the fault experiment.
    with Guest(arch, normal_kernel, disk, case / "reboot.log", cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        command = f"journalrecover check {mode}"
        if guest.shell(command) != f"{command}\njournalrecover: PASS\n$ ".encode():
            raise RuntimeError(f"{arch}: unexpected state after reboot; see {guest.serial}")
    print(f"journalrecover: PASS ({arch} {mode})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path, help="new directory for disks and serial logs")
    parser.add_argument("--service-recovery", action="store_true",
                        help="exercise proxy recovery after a file backend exits")
    parser.add_argument("--rounds", type=int,
                        help="number of service recovery rounds (default: 1)")
    args = parser.parse_args()
    if args.rounds is not None and (not args.service_recovery or args.rounds < 1):
        parser.error("--rounds requires --service-recovery and a positive count")
    repo = Path(__file__).resolve().parents[2]
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-journal-") as build:
        src = Path(build) / "src"
        shutil.copytree(repo / "src", src, ignore=shutil.ignore_patterns(
            "*.o", "*.d", "*.asm", "*.sym", "*.img", ".arch-*"))
        journal = Path(build) / "tests/journal"
        journal.mkdir(parents=True)
        for name in ("probe.c", "recovery.c", "recovery.h", "recovery_kernel.c"):
            shutil.copyfile(repo / "tests/journal" / name, journal / name)
        make = ["make", "-C", str(src), f"ARCH={args.arch}"]
        subprocess.run([*make, "clean"], check=True)
        if args.service_recovery:
            subprocess.run([*make, "JOURNAL_RECOVERY_TEST=1",
                            "kernel/kernel-journal-recovery", "kernel/kernel",
                            "fs-journal-recovery.img"], check=True)
            rounds = args.rounds or 1
            for round_number in range(1, rounds + 1):
                round_output = out
                if rounds > 1:
                    round_output = out / f"round-{round_number:03d}"
                    round_output.mkdir()
                    print(f"{args.arch}: round {round_number}/{rounds}", flush=True)
                for mode, outcome in (("before", "before write -> head!"),
                                      ("commit", "after commit -> headtail!"),
                                      ("ack", "lost ACK -> headtail!")):
                    run_service_recovery(args.arch, src / "kernel/kernel-journal-recovery",
                                         src / "kernel/kernel",
                                         src / "fs-journal-recovery.img", round_output, mode, outcome)
            return
        subprocess.run([*make, "kernel/kernel", "kernel/kernel-journal-test", "fs.img"], check=True)
        for mode in ("before", "after", "split"):
            run_case(args.arch, src / "kernel/kernel", src / "kernel/kernel-journal-test",
                     src / "fs.img", out, mode)
    print(f"journal-test: PASS ({args.arch}); split transactions produced a mixed state")


if __name__ == "__main__":
    main()
