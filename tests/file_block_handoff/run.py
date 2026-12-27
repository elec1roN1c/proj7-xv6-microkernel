"""Exercise ordinary root file writes across a lost user-mode block service."""

import argparse
import io
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest, copy_disk

BSIZE = 1024
RECEIPT = struct.Struct("<IIQIIIi")
MAGIC = 0x31525746


def require(value, reason):
    if not value:
        raise ValueError(reason)


def disk_state(path, ino):
    """Inspect the home blocks and the image the published journal would replay."""
    with path.open("rb") as disk:

        def block(number):
            disk.seek(number * BSIZE)
            return disk.read(BSIZE)

        sb = block(1)
        magic, _, _, _, nlog, logstart, inostart, _ = struct.unpack_from("<8I", sb)
        require(magic == 0x10203040, "not the xv6 root superblock")
        head = block(logstart)
        (count,) = struct.unpack_from("<I", head)
        require(count < nlog, "invalid journal size")
        dests = struct.unpack_from(f"<{count}I", head, 4)
        redo = {n: block(logstart + 1 + i) for i, n in enumerate(dests)}

        def contents(image):
            table = inostart + ino // 16
            inode = image[table] if table in image else block(table)
            kind, _, _, _, size, data = struct.unpack_from("<4H2I", inode, (ino % 16) * 64)
            require(kind == 2 and size == 8, "unexpected root file inode")
            page = image[data] if data in image else block(data)
            return page[:size], RECEIPT.unpack_from(image.get(1, sb), 64)

        home = contents({})
        if sb[128:132] == b"RDO1":
            _, target, rid = struct.unpack_from("<IIQ", sb, 128)
            entry = block(inostart + ino // 16)
            data, = struct.unpack_from("<I", entry, (ino % 16) * 64 + 12)
            require(not dests and target == data and
                    home[1] == (MAGIC, 1, rid, ino, 0, 4, 4) and
                    sb[144:148] == b"NEXT", "invalid inline redo")
            return dests, home, (sb[144:148] + home[0][4:], home[1])
        return dests, home, contents(redo)


def cold(arch, normal, image, log, expected):
    with Guest(arch, normal, image, log, cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        word = expected.decode()
        require(
            f"joint cold {word} EOF".encode() in guest.shell("joint cold " + word),
            f"cold read failed: {log}",
        )


def snapshot(guest, disk, destination):
    guest.proc.send_signal(signal.SIGSTOP)
    try:
        _, status = os.waitpid(guest.proc.pid, os.WUNTRACED)
        require(os.WIFSTOPPED(status), "QEMU did not park")
        copy_disk(disk, destination)
    finally:
        guest.proc.send_signal(signal.SIGCONT)


def test_case(arch, kernel, normal, fixture, folder, target):
    folder.mkdir()
    mode = folder.name if folder.name in ("ack-before", "ack-after") else "run"
    marker = {"ack-before": "joint parked before ACK submit\n",
              "ack-after": "joint parked after ACK completion\n",
              "run": "joint parked post-kick before completion\n"}[mode]
    disk = folder / "disk.img"
    cut = folder / "cut.img"
    copy_disk(fixture, disk)
    with Guest(arch, kernel, disk, folder / "run.log", cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        start = len(guest.output)
        guest.proc.stdin.write(f"joint {mode} {target}\n".encode())
        guest.proc.stdin.flush()
        if target:
            guest.wait_for(marker.encode())
            snapshot(guest, disk, cut)
            guest.proc.stdin.write(b"go\n")
            guest.proc.stdin.flush()
        guest.wait_for(b"\n$ ", start=start)
        log = bytes(guest.output).decode()
    require("joint FAIL" not in log and "joint write 4\n" in log, "ordinary write failed")
    app, fs, old, ino, reported = map(
        int, re.search(r"joint app (\d+) fs (\d+) old (\d+) ino (\d+) target (\d+)", log).groups()
    )
    require(reported == target, "wrong cut block")
    new = int(re.search(r"joint alias DATA EOF block (\d+)", log)[1])
    file_ops = [
        tuple(map(int, m))
        for m in re.findall(r"joint file (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)", log)
    ]
    require(len(file_ops) == 2, f"unexpected file requests: {file_ops}")
    req = file_ops[0][3]
    require(
        file_ops == [(fs, app, 0x4602, req, 0, 4), (fs, app, 0x4604, req, 0, 4)],
        "expected a single WRITE and matching ACK",
    )
    committed = (MAGIC, 1, req, ino, 0, 4, 4)
    acked = (MAGIC, 2, req, ino, 0, 4, 4)
    if target:
        require(old != new, "block generation stayed the same")
        before, after = log.split(marker)
        block_event = r"joint block (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)"
        writes = re.findall(block_event, before)
        last = tuple(map(int, writes[-1]))
        retry = tuple(map(int, re.search(block_event, after).groups()))
        require(
            last[:2] == (old, fs)
            and retry[:2] == (new, fs)
            and last[3:] == retry[3:] and last[3:5] == (1, target)
            and last[5] in ((1, 2) if folder.name == "log-data" else (1,))
            and (last[2] >> 63) == (retry[2] >> 63) == 1
            and last[2] != retry[2],
            "missing retry of the same root block range",
        )
        events = [
            f"joint reset {old} status 0",
            f"joint map {new}",
            f"joint ready {new}",
            f"joint block {new} {fs} {retry[2]}",
            "joint write 4",
        ]
        ack_event = f"joint file {fs} {app} 17924 {req}"
        if mode == "run":
            events.insert(-1, ack_event)
        else:
            require(ack_event in before, "ACK not delivered before cut")
            require(re.findall(block_event, log.split(ack_event)[1]) ==
                    [writes[-1], tuple(map(str, retry))], "ACK must only write block 1 and retry it")
        positions = [after.index(e) for e in events]
        require(positions == sorted(positions), "invalid reset, retry or ACK order")
        dests, home, replay = disk_state(cut, ino)
        print(
            f"cut dev=1 block={target} count={last[5]} old={old} new={new} IPC={last[2]}->{retry[2]}"
            f" journal={dests} home={home} replay={replay}",
            flush=True,
        )
        if mode == "run":
            require(
                replay in [(b"seedDATA", (0,) * 7), (b"NEXTDATA", committed)],
                "cut image contains an inconsistent file/receipt pair",
            )
        else:
            expected = committed if mode == "ack-before" else acked
            require(not dests and home == replay == (b"NEXTDATA", expected),
                    "wrong ACK boundary or pending journal")
            with cut.open("rb") as old_disk, disk.open("rb") as new_disk:
                old_disk.seek(BSIZE)
                new_disk.seek(BSIZE)
                block = bytearray(old_disk.read(BSIZE))
                if folder.parent.name == "inline":
                    if mode == "ack-before":
                        require(block[128:132] == b"RDO1", "missing installed redo")
                    else:
                        require(not any(block[128:512]), "redo survived ACK")
                    block[128:512] = bytes(384)
                block[64 + 4] = 2
                require(block == new_disk.read(BSIZE), "ACK changed other superblock bytes")
        if folder.name == "log-data":
            require(not dests and replay[0] == b"seedDATA", "first log write published too early")
        if folder.name == "home-receipt":
            require(
                1 in dests and replay == (b"NEXTDATA", committed),
                "home receipt write occurred without a committed journal",
            )
        if dests:
            require(
                1 in dests and replay == (b"NEXTDATA", committed),
                "published journal omitted the file or receipt",
            )
        recovery = folder / "cut-reboot.img"
        copy_disk(cut, recovery)
        cold(arch, normal, recovery, folder / "cut-reboot.log", replay[0])
        clean, recovered, _ = disk_state(recovery, ino)
        require(not clean and recovered == replay, "journal replay disagrees with disk analysis")
    else:
        require(new == old and "joint reset" not in log, "unexpected control restart")
    final = (b"NEXTDATA", acked)
    clean, saved, _ = disk_state(disk, ino)
    require(not clean and saved == final, "live recovery did not persist the acknowledged write")
    cold(arch, normal, disk, folder / "final-reboot.log", final[0])
    clean, saved, _ = disk_state(disk, ino)
    require(not clean and saved == final, "final ordinary reboot changed the receipt")
    print(
        f"{arch} {folder.name} PASS app={app} fs={fs} block={old}->{new} id={req}"
        f" final={saved} alias=DATA EOF",
        flush=True,
    )

    return ino


def partial_redo(arch, normal, out, logstart, ino):
    # Model either half reaching disk before publication. Use actual committed
    # redo contents, but keep the pre-header snapshot's empty journal header.
    source = out / "home-receipt/cut.img"
    dests, _, replay = disk_state(source, ino)
    require(len(dests) == 2 and dests[1] == 1 and replay[0] == b"NEXTDATA", dests)
    for keep in (0, 1):
        image = out / f"partial-{keep}.img"
        copy_disk(out / "log-data/cut.img", image)
        with source.open("rb") as src, image.open("r+b") as dst:
            for i in (0, 1):
                off = (logstart + 1 + i) * BSIZE
                src.seek(off)
                dst.seek(off)
                dst.write(src.read(BSIZE) if i == keep else bytes(BSIZE))
        initial = (b"seedDATA", (0,) * 7)
        require(disk_state(image, ino) == ((), initial, initial), image)
        cold(arch, normal, image, out / f"partial-{keep}.log", initial[0])
        require(disk_state(image, ino) == ((), initial, initial), image)
        print(f"{arch} unpublished redo half {keep} PASS")


def build(arch, sha, work, out, cascade=False, physical=True):
    if sha:
        git = ["git", "-C", str(HERE.parents[1])]
        with tarfile.open(fileobj=io.BytesIO(subprocess.check_output(git + ["archive", sha, "src"]))) as tar:
            tar.extractall(work, filter="data")
    else:
        shutil.copytree(HERE.parents[1] / "src", work / "src")
    src = work / "src"
    shutil.copyfile(HERE / "joint.c", src / "user/joint.c")
    mk = work / "joint.mk"
    mk.write_text(
        "UPROGS += user/_joint\nfs.img: user/_joint\n"
        "user/_joint: private LDFLAGS += --strip-debug\n"
    )
    make = ["make", "-j4", "-f", "Makefile", "-f", str(mk), "ARCH=" + arch]
    if physical and (src / "kernel/fsredo.c").exists():
        # The original cuts require an actual journal header and redo pages.
        with mk.open("a") as f:
            f.write("kernel/fswrite.o: private CFLAGS += -DPROJ7_FULL_REDO\n")
        print("physical journal control: PROJ7_FULL_REDO", flush=True)
    normal = work / "normal"
    kernel = src / "kernel/kernel"
    with (out / "build.log").open("wb") as build:
        if not sha:
            subprocess.run(make + ["clean"], cwd=src, check=True, stdout=build, stderr=subprocess.STDOUT)
        subprocess.run(
            make + ["kernel/kernel", "fs.img"],
            cwd=src,
            check=True,
            stdout=build,
            stderr=subprocess.STDOUT,
        )
        shutil.copyfile(kernel, normal)
        if cascade:
            shutil.copyfile(HERE / "cascade.c", src / "kernel/cascade.c")
            with mk.open("a") as f:
                f.write("OBJS += kernel/cascade.o\nkernel/kernel: kernel/cascade.o\n"
                        "kernel/kernel: private LDFLAGS += --wrap=sys_ipc_reply --wrap=sys_fs_read_block\n")
        subprocess.run(
            ["git", "apply", str(HERE / "probe.patch")], cwd=work, check=True
        )
        subprocess.run(
            make + ["kernel/kernel"],
            cwd=src,
            check=True,
            stdout=build,
            stderr=subprocess.STDOUT,
        )
    return kernel, normal, src / "fs.img"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("output", type=Path)
    parser.add_argument("--ack", action="store_true", help="verify single-write ACK boundaries")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output(
        git + ["rev-parse", "--verify", args.candidate + "^{commit}"], text=True
    ).strip()
    print("candidate", sha, flush=True)
    with tempfile.TemporaryDirectory(prefix="joint-fs-block-") as tmp:
        work = Path(tmp)
        kernel, normal, fixture = build(args.arch, sha, work, out)
        with fixture.open("rb") as image:
            image.seek(BSIZE)
            logstart = struct.unpack("<8I", image.read(32))[5]
        for name, target in [
            ("control", 0),
            ("log-data", logstart + 1),
            ("log-header", logstart),
            ("home-receipt", 1),
        ]:
            ino = test_case(args.arch, kernel, normal, fixture, out / name, target)
        partial_redo(args.arch, normal, out, logstart, ino)
        if args.ack:
            for name in ("ack-before", "ack-after"):
                test_case(args.arch, kernel, normal, fixture, out / name, 1)
        has_inline = (work / "src/kernel/fsredo.c").exists()
    if has_inline and "PROJ7_DUAL_RECEIPTS" not in os.getenv("CPPFLAGS", ""):
        with tempfile.TemporaryDirectory(prefix="joint-inline-") as tmp:
            inline = out / "inline"
            inline.mkdir()
            images = build(args.arch, sha, Path(tmp), inline, physical=False)
            print("default inline journal", flush=True)
            for name in ("control", "publish", "ack-before", "ack-after"):
                test_case(args.arch, *images, inline / name, int(name != "control"))


if __name__ == "__main__":
    main()
