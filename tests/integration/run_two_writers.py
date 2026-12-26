"""Two concurrent root writes with one lost svcfs reply or pre-commit exit."""
import argparse
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest, copy_disk
from service.audit_root_write import MAGIC, RECEIPT, check_disk, require

WRITE, STATUS, ACK = 0x4602, 0x4603, 0x4604
INITIAL = b"0123456789XY"
DATA = (b"AAAA", b"BBB")
WINDOWS = ("before", "commit", "ack")


def build(arch, sha, out, work, pair_probe=None, sector_ack=False, joint_ack=False, fold_ack=False):
    raw = subprocess.check_output(["git", "archive", sha, "src"], cwd=HERE.parents[1])
    with tarfile.open(fileobj=io.BytesIO(raw)) as files:
        files.extractall(work, filter="data")
    src = work / "src"
    shutil.copyfile(HERE / "twowrite.c", src / "user/twowrite.c")
    make = ["make", "-j4", "ARCH=" + arch,
            "UPROGS=user/_init user/_sh user/_cat user/_twowrite"]
    if pair_probe:
        flags = "CPPFLAGS=-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES"
        if joint_ack:
            flags += " -DPROJ7_PAIR_ACK"
        if fold_ack:
            flags += " -DPROJ7_FOLD_ACK"
        make.append(flags + (" -DPROJ7_SECTOR_ACK" if sector_ack else ""))
    with (out / "build.log").open("wb") as log:
        subprocess.run(make + ["kernel/kernel", "fs.img"], cwd=src, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
        shutil.copyfile(src / "kernel/kernel", work / "normal")
        subprocess.run(["git", "apply", str(HERE / "twowrite.patch")], cwd=work, check=True)
        if pair_probe:
            pair_probe(src / "kernel")
        subprocess.run(make + ["kernel/kernel"], cwd=src, stdout=log,
                       stderr=subprocess.STDOUT, check=True)


def send(guest, cmd):
    guest.proc.stdin.write(cmd.encode() + b"\n")
    guest.proc.stdin.flush()


def exercise(arch, work, case, mode, target, window):
    case.mkdir()
    disk = case / "disk.img"
    copy_disk(work / "src/fs.img", disk)
    kernel = work / "src/kernel/kernel" if target else work / "normal"
    with Guest(arch, kernel, disk, case / "run.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        start = cursor = len(g.output)
        send(g, "twowrite " + mode)
        if target:
            for i in (1, 2):
                for phase in WINDOWS:
                    g.wait_for(b"pair parked\n", cursor)
                    if i == 1 and phase == "before":
                        g.wait_for(b"pair queued ", start)
                    cursor = len(g.output)
                    # The registered service is parked, the writer holds the gate,
                    # and no other process is writing this directsync disk.
                    cut = i == target and phase == window
                    if cut or phase == "ack":
                        copy_disk(disk, case / f"{i}-{phase}.img")
                    send(g, "x" if cut else "g")
                    if cut and phase == "before":
                        break  # STATUS and negative ACK follow, no WRITE reply.
                if i == target and window in ("before", "ack"):
                    g.wait_for(b"pair parked\n", cursor)
                    cursor = len(g.output)
                    copy_disk(disk, case / f"{i}-settled.img")
                    send(g, "g")
        g.wait_for(b"\n$ ", cursor)
    return (case / "run.log").read_text()


def reboot(arch, normal, image, case, name, expected):
    disk = case / (name + "-reboot.img")
    cmd = "cat left" if len(expected) == 1 else "cat left right"
    serial = case / (name + "-reboot.log")
    output = cmd.encode() + b"\n" + b"".join(expected) + b"$ "
    if normal is None:  # Offline replay uses the archived, independently booted copy.
        raw = serial.read_bytes()
        require(raw.startswith(f"qemu-system-{arch}64 ".encode()) and
                raw.endswith(b"\n$ " + output), serial)
        return disk
    copy_disk(image, disk)
    with Guest(arch, normal, disk, serial, cpus=3) as g:
        g.wait_for(b"\n$ ")
        start = len(g.output)
        send(g, cmd)
        g.wait_for(b"$ ", start)  # cat prints no newline after these files.
        require(g.output[start:] == output, case)
    return disk


def trace(log, target, window, pids, shared, inodes):
    """Match every service exchange, including the missing delivery and retry."""
    queued, = re.findall(r"^pair queued (\d+) (\d+) (\d+)$", log, re.M)
    waiting, ticket, serving = map(int, queued)
    require(ticket == serving + 1 and waiting in pids, queued)
    require(log.index("pair queued ") < log.index("pair exit "), "late contender")
    order = [1-pids.index(waiting), pids.index(waiting)]
    lines = [s for s in log.splitlines() if s.startswith(("pair rx ", "pair tx ",
                                                        "pair done ", "pair exit "))]
    old, = re.findall(r"^pair exit (\d+)$", log, re.M)
    old = int(old)
    new = int(lines[lines.index(f"pair exit {old}")+1].split()[2])
    require(old > 0 and new > 0 and new != old and old not in pids and new not in pids, "service PID")
    fs = old
    offset = 0
    tokens = set()
    for i, lane in enumerate(order, 1):
        pid = pids[lane]
        size = len(DATA[lane])
        cut = window if i == target else None
        decision = -2 if cut == "before" else size
        rid = request_id(i, shared)

        def rpc(op, arg, result, stop=None):
            nonlocal fs
            token = int(lines[0].split()[-1])
            require(token >> 63 == 1 and token not in tokens, "IPC token")
            tokens.add(token)
            fields = f"{fs} {pid} {op} {rid} {offset} {size}"
            require(lines.pop(0) == f"pair rx {fields} {arg} {token}", f"receive {fields}")
            if stop != "before":
                require(lines.pop(0) == f"pair tx {fields} {result} {token}", f"reply {fields}")
            if stop:
                require(lines.pop(0) == f"pair exit {old}", f"wrong exit at {stop}")
                fs = new

        rpc(WRITE, inodes[lane], size, cut if cut != "ack" else None)
        if cut in ("before", "commit"):
            rpc(STATUS, 0, decision)
        if cut == "ack":
            rpc(ACK, decision, decision, cut)
        rpc(ACK, decision, decision)
        offset += 0 if decision < 0 else size
        require(lines.pop(0) == f"pair done {pid} {max(-1, decision)} {offset}", "early or wrong completion")
        if not shared:
            offset = 0
    require(not lines, f"extra exchanges {lines}")
    return order


def request_id(i, shared):
    # Fresh fixture. First writes into empty files do not allocate overwrite IDs.
    return (1 << 32) + i if shared else (i << 32) + 1


def audit(arch, normal, case, mode, target, window, log):
    shared = mode == "shared"
    start, = re.findall(r"^pair start (\d+) (\d+) (\d+) (\d+)$", log, re.M)
    pids, inodes = list(map(int, start[::2])), list(map(int, start[1::2]))
    require(0 < min(pids) and pids[0] != pids[1] and (inodes[0] == inodes[1]) == shared, start)
    require("FAIL" not in log and log.endswith("pair offsets PASS\n$ "), case)
    if target:
        order = trace(log, target, window, pids, shared, inodes)
    else:
        # The control has no observation hooks. The unequal lengths identify the last writer.
        with (case / "disk.img").open("rb") as f:
            f.seek(1024 + 64)
            count = RECEIPT.unpack(f.read(RECEIPT.size))[5]
        order = [1, 0] if count == 4 else [0, 1]

    data = [INITIAL] * (1 if shared else 2)
    receipt = (0,)*7
    results = [0, 0]
    off = 0

    def verify(image, cold=None):
        def inspect(path):
            for ino, content in zip(inodes, data):
                check_disk(path, ino, content, receipt)
        inspect(image)
        if cold:
            inspect(reboot(arch, normal, image, case, cold, data))

    for i, lane in enumerate(order, 1):
        cut = window if i == target else None
        part = DATA[lane]
        size = len(part)
        slot = 0 if shared else lane
        if cut == "before":
            results[lane] = -1
            verify(case / f"{i}-before.img", "cut")
        else:
            results[lane] = size
            data[slot] = data[slot][:off] + part + data[slot][off+size:]
            fields = (request_id(i, shared), inodes[lane], off, size, size)
            if cut == "commit":
                receipt = (MAGIC, 1, *fields)
                verify(case / f"{i}-commit.img", "cut")
            receipt = (MAGIC, 2, *fields)
            if target:
                verify(case / f"{i}-ack.img", "cut" if cut == "ack" else None)
            if shared:
                off += size
        if cut in ("before", "ack"):
            verify(case / f"{i}-settled.img")
    require(re.findall(r"^pair result (.*)$", log, re.M) == [f"{results[0]} {results[1]}"], "return values")
    verify(case / "disk.img", "final")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    out = args.out.resolve()
    out.mkdir(parents=True)
    print(args.arch, sha, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(args.arch, sha, out, work)
        for mode in ("separate", "shared"):
            for target, window in [(0, "normal")] + [(i, w) for i in (1, 2) for w in WINDOWS]:
                case = out / f"{mode}-{target}-{window}"
                log = exercise(args.arch, work, case, mode, target, window)
                audit(args.arch, work / "normal", case, mode, target, window, log)
                print(args.arch, case.name, "PASS", flush=True)


if __name__ == "__main__":
    main()
