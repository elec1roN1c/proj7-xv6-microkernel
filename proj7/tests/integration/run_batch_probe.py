"""Isolated two-receipt storage experiment. Does not replace the live write path."""
import argparse
import io
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tarfile
import tempfile

from run_two_writers import HERE, INITIAL, request_id, send
from baseline_compare.run import counters, request
from journal.run import Guest, journal_header
from service.audit_root_write import MAGIC, RECEIPT, check_disk, read_block, require


def build(arch, sha, out, work):
    raw = subprocess.check_output(["git", "archive", sha, "src"], cwd=HERE.parents[1])
    with tarfile.open(fileobj=io.BytesIO(raw)) as files:
        files.extractall(work, filter="data")
    probe = work / "tests/journal/probe.c"
    probe.parent.mkdir(parents=True)
    shutil.copyfile(HERE / "batch_probe.c", probe)
    for name in ("left", "right"):
        (work / "src" / name).write_bytes(INITIAL + b"\n")
    make = ["make", "-j4", "ARCH=" + arch, "UPROGS=user/_init user/_sh user/_echo user/_cat left right"]
    targets = ["kernel/kernel", "kernel/kernel-journal-test", "fs.img"]
    with (out / "build.log").open("wb") as log:
        subprocess.run(make + targets, cwd=work / "src", stdout=log, stderr=subprocess.STDOUT, check=True)

        # Private second build, solely for the high-water mark comparison.
        shutil.copyfile(work / "src/kernel/kernel", work / "normal")
        if "PROJ7_DUAL_RECEIPTS" in (work / "src/kernel/fswrite.c").read_text():
            make += ["-W", "kernel/fswrite.c", "CPPFLAGS=-DPROJ7_DUAL_RECEIPTS"]
        else:
            subprocess.run(["git", "apply", str(HERE / "batch_seed.patch")], cwd=work, check=True)
        subprocess.run(make + ["kernel/kernel"], cwd=work / "src", stdout=log,
                       stderr=subprocess.STDOUT, check=True)


def observe(arch, kernel, disk, case, code):
    sock = kernel.parent / "batch.sock"
    sock.unlink(missing_ok=True)
    with Guest(arch, kernel, disk, case / "run.log", cpus=3, qmp=sock) as g:
        g.wait_for(b"batch ready\n")
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), case)
                request(stream, "qmp_capabilities")
                before = counters(stream)
                send(g, code)
                point = code[1] if code[1] in "ba" else "f"
                g.wait_for(f"batch stopped {point}\n".encode())
                after = counters(stream)
    delta = {k: after[k]-before[k] for k in before}
    (case / "io.json").write_text(json.dumps(delta, indent=2) + "\n")
    return delta


def verify(arch, normal, case, shared, window, delta):
    lanes = re.findall(r"^batch lane (\d+) ino (\d+) block (\d+)$",
                       (case / "run.log").read_text(), re.M)
    require([row[0] for row in lanes] == ["0", "1"], case)
    ino, block = zip(*[(int(i), int(b)) for _, i, b in lanes])
    require((ino[0] == ino[1]) == shared and (block[0] == block[1]) == shared, lanes)
    old = INITIAL + b"\n"
    left = b"AAAABBB789XY\n" if shared else b"AAAA456789XY\n"
    right = old if shared else b"BBB3456789XY\n"
    changed = {block[0]: left}
    if not shared:
        changed[block[1]] = right
    empty = (0,)*7
    first = (MAGIC, 1, request_id(1, shared), ino[0], 0, 4, 4)
    second = (MAGIC, 1, request_id(2, shared), ino[1], 4 if shared else 0, 3, 3)

    def receipts(buf):
        return tuple(RECEIPT.unpack_from(buf, offset) for offset in (64, 96))

    cut = case / "cut.img"
    blocks, payloads = journal_header(cut)
    targets = [block[0], 1] + ([] if shared else [block[1]])
    require(blocks == (tuple(targets) if window == "a" else ()), (case, blocks))
    if window in "ba":
        # Publication must be the only difference. Rule out an early stop
        # before staging, or a cut after the home blocks were installed.
        with cut.open("rb") as f:
            require(receipts(read_block(f, 1)) == (empty, empty), case)
            for number, data in changed.items():
                require(read_block(f, number).startswith(old), case)
                require(payloads[targets.index(number)].startswith(data), case)
        require(receipts(payloads[1]) == (first, second), case)

    def acked(record):
        return (MAGIC, 2, *record[2:])

    expected = {
        "b": (empty, empty), "a": (first, second),
        "l": (acked(first), second), "r": (first, acked(second)),
        "d": (acked(first), acked(second)), "t": (acked(second), empty),
        "n": (second, empty),
    }[window]
    if window == "b":
        left = right = old
    if window not in "ba":
        with cut.open("rb") as f:
            require(receipts(read_block(f, 1)) == expected, case)
    recovered = case / "recover.img"
    shutil.copyfile(cut, recovered)
    with Guest(arch, normal, recovered, case / "recover.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        require(g.output.count(b"recovering tail ") == len(blocks), case)
        require(g.shell("cat left right") == b"cat left right\n" + left + right + b"$ ", case)
    check_disk(recovered, ino[0], left, expected[0])
    if not shared:
        check_disk(recovered, ino[1], right, expected[0])
    with recovered.open("rb") as f:
        actual = receipts(read_block(f, 1))
        require(actual == expected, (case, actual))
    if window == "n":
        require(first not in actual and second in actual, "single-slot control missed")
        print("negative control: both writes visible, first receipt missing")
    print("slots", actual, "replayed", len(blocks))
    # Compare device traffic after both ACKs, not throughput of the parked kernel.
    if window in "dt":
        ops, kib = (12, 14) if window == "t" else ((7, 8) if shared else (10, 10))
        require((delta["wr_operations"], delta["wr_bytes"]) == (ops, kib*1024), delta)


def check_seed(arch, case, normal, candidate):
    # First request ACKed, second still pending. Only reuse the ACKed slot.
    with (case / "recover.img").open("rb") as f:
        pending = RECEIPT.unpack_from(read_block(f, 1), 96)
    for name, kernel, key in (("old", normal, 2), ("max", candidate, 3)):
        disk = case / f"{name}.img"
        shutil.copyfile(case / "recover.img", disk)
        with Guest(arch, kernel, disk, case / f"{name}.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            # echo writes the text and newline separately. The latter gets an ID.
            g.shell("echo next > fresh")
            require(g.shell("cat fresh") == b"cat fresh\nnext\n$ ", case)
        with disk.open("rb") as f:
            sb = read_block(f, 1)
        fresh = RECEIPT.unpack_from(sb, 64)
        require(RECEIPT.unpack_from(sb, 96) == pending and fresh[3] != pending[3], case)
        require(fresh[:3] == (MAGIC, 2, (key << 32) + 1) and fresh[4:] == (4, 1, 1), fresh)
        require((fresh[2] == pending[2]) == (name == "old"), "unexpected ID reuse")
        print("seed", name, "fresh", fresh, "pending", pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    print(arch, sha, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(arch, sha, out, work)
        normal = work / "normal"
        seed = work / "src/fs.img"
        with Guest(arch, normal, seed, out / "seed.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            require(g.shell("cat left right") == b"cat left right\n" + (INITIAL + b"\n")*2 + b"$ ", out)
        for mode in "fs":  # separate files, then shared inode
            for window in "balrdtn":
                code = mode + window
                case = out / code
                case.mkdir()
                disk = case / "cut.img"
                shutil.copyfile(seed, disk)
                delta = observe(arch, work / "src/kernel/kernel-journal-test", disk, case, code)
                verify(arch, normal, case, mode == "s", window, delta)
                if code == "fl":
                    check_seed(arch, case, normal, work / "src/kernel/kernel")
                print(arch, code, "ops", delta["wr_operations"], "bytes", delta["wr_bytes"], "PASS", flush=True)


if __name__ == "__main__":
    main()
