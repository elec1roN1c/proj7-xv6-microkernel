"""Verify independent durable receipts via svcfs, including restart and cold boot."""
import argparse
import io
import json
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tarfile
import tempfile

from run_two_writers import HERE, INITIAL, send
from run_batch_probe import observe
from baseline_compare.run import counters, request
from journal.run import Guest, copy_disk, journal_header
from service.audit_root_write import MAGIC, RECEIPT, read_block, require


def build(arch, sha, out, work, sector_ack, fold_ack=False):
    raw = subprocess.check_output(["git", "archive", sha, "src"], cwd=HERE.parents[1])
    with tarfile.open(fileobj=io.BytesIO(raw)) as files:
        files.extractall(work, filter="data")
    test = work / "tests/journal"
    test.mkdir(parents=True)
    for source, dest in (("batch_probe.c", "probe.c"), ("slots_guest.c", "recovery.c"),
                         ("slots_kernel.c", "recovery_kernel.c")):
        shutil.copyfile(HERE / source, test / dest)
    shutil.copyfile(HERE.parent / "journal/recovery.h", test / "recovery.h")
    src = work / "src"
    for name in ("left", "right", "fresh"):
        (src / name).write_bytes(INITIAL + b"\n")
    flags = "-DPROJ7_DUAL_RECEIPTS" + (" -DPROJ7_SECTOR_ACK" if sector_ack else "")
    if fold_ack:
        flags += " -DPROJ7_PAIR_WRITES -DPROJ7_PAIR_ACK -DPROJ7_FOLD_ACK"
        shutil.copyfile(HERE / "twowrite.c", src / "user/twowrite.c")
    (work / "slots.mk").write_text("CFLAGS += " + flags + "\n")
    make = ["make", "-j4", "ARCH=" + arch, "JOURNAL_RECOVERY_TEST=1",
            "-f", "Makefile", "-f", "../slots.mk",
            "UPROGS=user/_init user/_sh user/_cat user/_echo user/_journalrecover left right fresh"]
    if fold_ack:
        make[-1] += " user/_twowrite"
    targets = ["kernel/kernel", "kernel/kernel-journal-test", "kernel/kernel-journal-recovery", "fs.img"]
    with (out / "build.log").open("wb") as log:
        subprocess.run(make + targets, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    return make


def superblock(image):
    with image.open("rb") as f:
        return read_block(f, 1)


def records(sb):
    return tuple(RECEIPT.unpack_from(sb, off) for off in (64, 96))



def live(arch, work, case, first):
    case.mkdir()
    disk = case / "disk.img"
    copy_disk(work / "src/fs.img", disk)
    kernel = work / "src/kernel/kernel-journal-recovery"
    with Guest(arch, kernel, disk, case / "live.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        send(g, f"journalrecover f{first} live")
        for phase in ("pending", "replaced", "stale"):
            g.wait_for(f"slots {phase}\n".encode())
            (case / (phase+".bin")).write_bytes(superblock(disk))
            send(g, "")
        g.wait_for(b"slots PASS\n$ ")
    pair = records((case / "pending.bin").read_bytes())
    swapped = (case / "replaced.bin").read_bytes()
    require([r[1:3] for r in pair] == [(1, (1 << 32)+1), (1, (2 << 32)+1)], pair)
    require(records(swapped)[1-first] == pair[1-first] and
            records(swapped)[first][1:3] == (1, (3 << 32)+1), case)
    require(swapped == (case / "stale.bin").read_bytes(), "late ACK changed pending record")
    final = superblock(disk)
    (case / "final.bin").write_bytes(final)
    require([i for i in range(1024) if swapped[i] != final[i]] == [68, 100] and
            all(r[1] == 2 for r in records(final)), "unexpected final ACK")
    print(arch, case.name, "PASS", pair, records(swapped), records(final), flush=True)


def exercise(arch, kernel, case, code, step, expected, ack_bytes):
    previous = "reuse"
    disk = case / "disk.img"
    sock = kernel.parent / "slots.sock"
    sock.unlink(missing_ok=True)
    with Guest(arch, kernel, disk, case / (step+".log"), cpus=3, qmp=sock) as g:
        g.wait_for(b"\n$ ")
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), case)
                request(stream, "qmp_capabilities")
                send(g, f"journalrecover {code} {step}")
                phases = ("ready", "full", "one", "duplicate", "reuse") if step == "start" else (
                    "resume", "late", "both")
                before = None
                for phase in phases:
                    g.wait_for(f"slots {phase}\n".encode())
                    after = counters(stream)
                    sb = superblock(disk)
                    require(not journal_header(disk)[0], phase)
                    (case / (phase+".bin")).write_bytes(sb)
                    if before is not None:
                        ops = after["wr_operations"] - before["wr_operations"]
                        written = after["wr_bytes"] - before["wr_bytes"]
                        want = {"one": (1, ack_bytes), "reuse": (6, 6144 + ack_bytes),
                                "both": (1, ack_bytes)}
                        require((ops, written) == want.get(phase, (0, 0)), (phase, ops, written))
                        print(code, phase, "writes", ops, "bytes", written, records(sb), flush=True)
                    before = after
                    if phase == "ready":
                        require(records(sb) == tuple(expected), (phase, records(sb), expected))
                    else:
                        prior = (case / (previous+".bin")).read_bytes()
                        index = int(code[1])
                        changes = [j for j, (x, y) in enumerate(zip(prior, sb)) if x != y]
                        if phase == "reuse":
                            start = 64 + 32*index
                            fresh = records(sb)[index]
                            key = 2 if code[0] == "s" else 3
                            mark = sb[128:136]
                            require(mark in (bytes(8), struct.pack("<II", key, key ^ 0xffffffff)) and
                                    (mark != bytes(8) or not any(prior[128:136])) and
                                    changes and all(start <= j < start+32 or 128 <= j < 136
                                                    for j in changes), changes)
                            require(fresh[:3] == (MAGIC, 2, (key << 32) + 1) and
                                    fresh[3] not in (expected[0][3], expected[1][3]) and
                                    fresh[4:] == (0, 4, 4), fresh)
                        elif phase in ("one", "both"):
                            slot = index if phase == "one" else 1-index
                            require(changes == [68 + slot*32] and records(sb)[slot][1] == 2, changes)
                        else:
                            require(not changes, (phase, changes))
                    previous = phase
                    send(g, "")
                g.wait_for(b"slots PASS\n$ ")
                require(b"slots FAIL" not in g.output, case)


def resume_pairs(arch, work, out, make, sector):
    # Only the fault-injection kernel is rebuilt with the parking points.
    # Recovery uses the saved private adapter and a normal, unmodified svcfs.
    from run_pair import probe, run, verify
    subprocess.run(["git", "apply", str(HERE / "twowrite.patch")], cwd=work, check=True)
    probe(work / "src/kernel", True, True, True)
    with (out / "build.log").open("ab") as log:
        subprocess.run(make + ["kernel/kernel"], cwd=work / "src", stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    pair = out / "pair"
    run(arch, work, pair, "ok", True, True)
    verify(arch, work, pair, "ok", False, sector, True, True, True)
    expected = records(superblock(pair / "confirm.img"))
    for point in ("confirm", "receipt-only", "clear-only"):
        for first in (0, 1):
            code = ("f" if expected[0][5] == 4 else "r") + str(first)
            case = out / f"{point}-{first}"
            case.mkdir()
            disk = case / "disk.img"
            copy_disk(pair / (point + ".img"), disk)
            print("resume", point, code)
            for step in ("start", "finish"):
                exercise(arch, work / "recovery", case, code, step, expected, 512 if sector else 1024)
            with Guest(arch, work / "normal", disk, case / "final.log", cpus=3) as g:
                g.wait_for(b"\n$ ")
                require(g.shell("cat left right fresh") ==
                        b"cat left right fresh\nAAAA456789XYBBB3456789XYNEXT456789XY\n$ ", case)
            require(superblock(disk) == (case / "both.bin").read_bytes(), case)
            print(arch, case.name, "PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--sector-ack", action="store_true")
    parser.add_argument("--fold-ack", action="store_true")
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    print(arch, sha, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        make = build(arch, sha, out, work, args.sector_ack, args.fold_ack)
        kernels = work / "src/kernel"
        if args.fold_ack:
            shutil.copyfile(kernels / "kernel", work / "normal")
            shutil.copyfile(kernels / "kernel-journal-recovery", work / "recovery")
        for code in ("f0", "f1", "s0", "s1", "legacy"):
            case = out / code
            case.mkdir()
            disk = case / "disk.img"
            copy_disk(work / "src/fs.img", disk)
            observe(arch, kernels / "kernel-journal-test", disk, case,
                    "ft" if code == "legacy" else code[0]+"a")
            if code == "legacy":
                prior = records(superblock(disk))
                require(prior[0][1:3] == (2, (2 << 32)+1) and prior[1] == (0,)*7, prior)
                with Guest(arch, kernels / "kernel", disk, case / "legacy.log", cpus=3) as g:
                    g.wait_for(b"\n$ ")
                    g.shell("echo next > more")
                    require(g.shell("cat more") == b"cat more\nnext\n$ ", case)
                final = records(superblock(disk))
                require(final[0][1:3] == (2, (3 << 32)+1) and final[1] == (0,)*7, final)
                print(arch, "legacy PASS", prior, final)
                continue
            blocks, pages = journal_header(disk)
            require(1 in blocks and len(blocks) == (3 if code[0] == "f" else 2), blocks)
            expected = records(pages[blocks.index(1)])
            require([r[1] for r in expected] == [1, 1], expected)
            for step in ("start", "finish"):
                exercise(arch, kernels / "kernel-journal-recovery", case, code, step, expected,
                         512 if args.sector_ack else 1024)
            with Guest(arch, kernels / "kernel", disk, case / "final.log", cpus=3) as g:
                g.wait_for(b"\n$ ")
                data = b"AAAA456789XY\nBBB3456789XY\n" if code[0] == "f" else b"AAAABBB789XY\n0123456789XY\n"
                cmd = "cat left right fresh"
                require(g.shell(cmd) == cmd.encode() + b"\n" + data + b"NEXT456789XY\n$ ", case)
            require(superblock(disk) == (case / "both.bin").read_bytes(), case)
            print(arch, code, "PASS", flush=True)

        # Only this private service simulates missing decisions. No kernel
        # state or receipt is modified by the injection itself.
        svc = work / "src/user/svcfs.c"
        text = svc.read_text()
        line = "int result = request.op == SVC_FILE_STATUS"
        require(text.count(line) == 1, "unexpected svcfs dispatch")
        svc.write_text(text.replace(line, """static int acks;
      int drop = request.op == SVC_FILE_ACK && (++acks <= 2 || acks == 4);
      int result = drop ? SVC_RESULT_UNKNOWN : request.op == SVC_FILE_STATUS"""))
        with (out / "build.log").open("ab") as log:
            subprocess.run(make + ["kernel/kernel-journal-recovery"], cwd=work / "src",
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        for first in (0, 1):
            live(arch, work, out / f"live{first}", first)
        if args.fold_ack:
            svc.write_text(text)
            resume_pairs(arch, work, out, make, args.sector_ack)


if __name__ == "__main__":
    main()
