"""Compare the shipped kernels using one BUAA application and fixture per ISA."""
import argparse
import csv
from contextlib import contextmanager
import hashlib
import io
from itertools import permutations
import json
import lzma
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

BASE = "41290d31543e3e092c146d0bfd266f3ea16b30ce"
CURRENT = "3f6103ec974b562ebd057bfb4dad7d65851c889f"
HOT_READ = "c9e16542ee3e6659bf0b697d85cfbc9ac2c48c45"
BEFORE_PAIR = "be807a4305f358f0770ffa05d1bc2d1b7e1d1526"
BEFORE_LAYOUT = "43846a9f8f534f3f29fad6dcc204b68c5b96dfe5"
BEFORE_ACK = "a15bec49f8f157fba41b45e22b9a8aaff9649c22"
BEFORE_GATE = "c0db93b7cda13c10a2eda6004554d66e94ed9ed2"
BEFORE_CACHE = "4cd1984c1f3c985ad0f539f046e1cd825eecb30a"
BEFORE_SLOTS = "2f35705a05ab12e5d2aeeffa84e55cddb57cca50"
BEFORE_MEMORY = "641c6330369895ecdefd38256eba862221b4a33a"
LOOKUP = "5af9fab50ee4a237ddb344869f37ee2b9c3e19d0"
READS = [("cold", 1024, 1), ("hot", 512, 1), ("hot", 1024, 1), ("hot", 1024, 2)]
WRITES = [("write", 4, 1), ("write", 4, 2), ("write", 1024, 1)]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(arch, work, out, candidate=None, team=CURRENT, layout=False, paired=False, previous_pair=None,
          sector_ack=False, growth=False, window=False, seed=None):
    kernels = {}
    third = ("candidate", candidate) if candidate else ("control", CURRENT)
    versions = [("buaa", BASE), ("team", team), third]
    if previous_pair:
        versions.insert(2, ("previous", previous_pair))
    if layout:
        versions.insert(1, ("unpaired", BEFORE_PAIR))
    for name, sha in versions:
        tree = work / name
        data = subprocess.check_output(["git", "archive", sha, "src"], cwd=HERE.parents[1])
        with tarfile.open(fileobj=io.BytesIO(data)) as files:
            files.extractall(tree, filter="data")
        src = tree / "src"
        cmd = ["make", "-j4", f"ARCH={arch}", "kernel/kernel"]
        if paired and name in ("candidate", "previous"):
            cmd.append("CPPFLAGS=-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES"
                       + (" -DPROJ7_SECTOR_ACK" if sector_ack and name == "candidate" else ""))
        if name == "control":
            # Diagnostic only. Preserve user block I/O, the shared gate and exec.
            path = src / "kernel/file.c"
            text = path.read_text()
            for expr in ("service_dev && f->ip->type == T_FILE",
                         "root && n > 0 && fs_write_eligible(f->ip, f->off, n)"):
                require(text.count(expr) == 1, expr)
                text = text.replace(expr, "0 && " + expr)
            path.write_text(text)
        if name == "buaa":
            program = "growth" if growth else "pairbench"
            source = "window.c" if window else f"{program}.c"
            shutil.copyfile(HERE / source, src / f"user/{program}.c")
            extra = " user/_mkdir user/_mount" if growth else ""
            cmd += [f"UPROGS=user/_init user/_sh user/_{program}{extra}", "fs.img"]
            image = src / "fs.img"
        with (out / f"{name}.build.log").open("wb") as log:
            subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        kernels[name] = src / "kernel/kernel"
    if seed is not None:
        # Formatting the appended ext2 volume generates a new UUID and timestamps.
        # Restore the exact pre-trial bytes before comparing any image hashes.
        with lzma.open(seed, "rb") as saved, image.open("wb") as disk:
            shutil.copyfileobj(saved, disk)
    else:
        seed_fixture(arch, kernels["buaa"], image, out, growth,
                     bool(previous_pair) or growth or team in (LOOKUP, BEFORE_SLOTS, BEFORE_CACHE))
    if layout:
        del kernels["buaa"]  # BUAA provides only the application and seed disk.
    hashes = {k: digest(p) for k, p in kernels.items()}
    hashes["image"] = digest(image)
    hashes["binary"] = digest(image.parent / f"user/_{program}")
    (out / "build.json").write_text(json.dumps(dict(base=BEFORE_PAIR if layout else BASE,
        current=team, candidate=candidate, previous_pair=previous_pair, arch=arch,
        cpus=sorted(os.sched_getaffinity(0)), hashes=hashes), indent=2) + "\n")
    return kernels, image, hashes["image"]


def seed_fixture(arch, kernel, image, out, growth, retry):
    with boot(arch, kernel, image, out / "seed.log", retry_harts=retry) as g:
        if growth:
            for folder in ("/mnt", "/fat"):
                require(g.shell(f"mkdir {folder}") == f"mkdir {folder}\n$ ".encode(), "seed")
        else:
            require(g.shell("pairbench seed") == b"pairbench seed\nseeded\n$ ", "seed")


def request(stream, cmd):
    stream.write(json.dumps({"execute": cmd}).encode() + b"\n")
    while True:
        reply = json.loads(stream.readline())
        if "event" not in reply:
            return reply["return"]


def counters(stream):
    dev, = [d for d in request(stream, "query-blockstats") if d["device"] == "x0"]
    return {k: dev["stats"][k] for k in ("rd_operations", "wr_operations", "rd_bytes",
            "wr_bytes", "rd_total_time_ns", "wr_total_time_ns", "flush_operations")}


def measure(g, stream, case):
    mode, chunk, clients = case
    cmd = f"pairbench {mode} {chunk} {clients}\n".encode()
    pos = len(g.output)
    g.proc.stdin.write(cmd)
    g.proc.stdin.flush()
    g.wait_for(b"READY\n", pos)
    before = counters(stream)
    pos = len(g.output)
    start = time.monotonic_ns()
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"!", pos)
    elapsed = time.monotonic_ns() - start
    after = counters(stream)
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"\n$ ", pos)
    require(b"verified\n$ " in g.output[pos:] and b"FAIL" not in g.output, g.serial)
    io_delta = {k: after[k]-before[k] for k in before}
    if mode == "hot":
        require(io_delta["rd_operations"] == 0, f"unexpected cache miss: {g.serial}")
    if mode == "cold":
        require(io_delta["rd_bytes"] >= 128*1024, f"not cold: {g.serial}")
    if mode not in ("write", "ticket"):
        require(io_delta["wr_operations"] == 0, g.serial)
    count = {"hot": 128*16384//chunk, "cold": 128, "write": 256 if chunk == 4 else 64,
             "ticket": 256, "window": 32 * chunk}[mode]
    print(g.serial.name, mode, chunk, clients, elapsed//1000, io_delta["rd_operations"],
          io_delta["wr_operations"], flush=True)
    return dict(mode=mode, chunk=chunk, clients=clients, calls=count, host_ns=elapsed, **io_delta)


def receipt(disk):
    with disk.open("rb") as f:
        f.seek(1024+64)
        return f.read(32)


@contextmanager
def boot(arch, kernel, disk, log, retry_harts, sha=None, **options):
    # LoongArch sometimes stalls after the hart banners, before init.
    # Retry only this pre-shell timeout and preserve the original console.
    # Never discard a measurement or re-run an application command.
    retry = retry_harts and arch == "loongarch"
    if retry and sha is None:
        sha = digest(disk)
    for attempt in range(3):
        with Guest(arch, kernel, disk, log, cpus=3, **options) as g:
            try:
                g.wait_for(b"\n$ ")
            except RuntimeError as exc:
                if (not retry or attempt == 2 or "timed out" not in str(exc)
                        or b"hart " not in g.output or b"init:" in g.output):
                    raise
            else:
                yield g
                return
        saved = log.with_suffix(f".boot-timeout-{attempt+1}.log")
        log.rename(saved)
        print(f"pre-shell timeout: {saved.name}", flush=True)
        require(digest(disk) == sha, "disk changed on stalled boot")
        if "qmp" in options:
            options["qmp"].unlink(missing_ok=True)


def verify(arch, name, kernel, disk, log, case, count, retry_harts=False):
    _, chunk, clients = case
    raw = receipt(disk)
    if name not in ("team", "candidate", "previous", "unpaired"):
        require(raw == bytes(32), f"unexpected receipt: {log}")
    else:
        magic, state, req, ino, off, n, result = struct.unpack("<IIQIIIi", raw)
        words = count//clients
        require(req >> 32 and ino > 1 and (magic, state, n, result) == (0x31525746, 2, chunk, chunk), raw.hex())
        if case[0] == "ticket":
            require((req & 0xffffffff) == 1 and off % chunk == 0 and off < words*chunk, raw.hex())
        else:
            require((req & 0xffffffff, off) == (words, (words-1)*chunk), raw.hex())
    with disk.open("rb") as f:
        f.seek(1024+96)
        second = f.read(32)
    with boot(arch, kernel, disk, log.with_suffix(".reboot.log"), retry_harts) as g:
        cmd = f"pairbench check {chunk} {clients}"
        require(g.shell(cmd) == f"{cmd}\nchecked\n$ ".encode(), g.serial)
    with disk.open("rb") as f:
        f.seek(1024+64)
        require(f.read(64) == raw + second, "receipt changed on reboot")
    return raw.hex()


def sample(arch, name, kernel, fixture, sha, work, log, cases, retry_harts=False,
           copy_fixture=shutil.copyfile, capture_bytes=0):
    disk = work / "trial.img"
    copy_fixture(fixture, disk)
    require(digest(disk) == sha and receipt(disk) == bytes(32), "bad fixture")
    sock = work / "qmp"
    sock.unlink(missing_ok=True)
    with boot(arch, kernel, disk, log, retry_harts, sha, qmp=sock) as g:
        require((b"init: required svcfs ready" in g.output) == (name != "buaa"), log)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), log)
                request(stream, "qmp_capabilities")
                rows = [measure(g, stream, case) for case in cases]
    if cases[0][0] in ("write", "ticket"):
        if capture_bytes:
            with disk.open("rb") as source:
                rows[0]["before_reboot"] = source.read(capture_bytes)
        rows[0]["receipt"] = verify(arch, name, kernel, disk, log, cases[0], rows[0]["calls"], retry_harts)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--candidate", help="replace the diagnostic control with a receipt-enabled commit")
    parser.add_argument("--save-seed", action="store_true", help="keep the initial disk for instrumented replays")
    base = parser.add_mutually_exclusive_group()
    base.add_argument("--hot-read-base", action="store_true", help="compare candidate against c9e1654")
    base.add_argument("--redo-base", action="store_true", help="compare candidate against be807a4")
    base.add_argument("--layout-base", action="store_true", help="use be807a4 and 43846a9 as controls")
    base.add_argument("--ack-base", action="store_true", help="compare against a15bec4 and BUAA")
    base.add_argument("--gate-base", action="store_true", help="compare against c0db93b and BUAA")
    base.add_argument("--lookup-base", action="store_true", help="compare against 5af9fab and BUAA")
    base.add_argument("--before-cache", action="store_true", help="compare with 4cd1984 and BUAA")
    base.add_argument("--before-slots", action="store_true", help="compare with 2f35705 and BUAA")
    base.add_argument("--before-memory", action="store_true", help="compare with 641c633 and BUAA")
    args = parser.parse_args()
    if (args.hot_read_base or args.redo_base or args.layout_base or args.ack_base or
            args.gate_base or args.lookup_base or args.before_memory or args.before_slots or args.before_cache) and not args.candidate:
        parser.error("a comparison base requires --candidate")
    if args.candidate:
        args.candidate = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", args.candidate + "^{commit}"],
            cwd=HERE.parents[1], text=True).strip()
    arch, out = args.arch, args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        team = BEFORE_PAIR if args.redo_base else HOT_READ if args.hot_read_base else CURRENT
        if args.layout_base:
            team = BEFORE_LAYOUT
        elif args.ack_base:
            team = BEFORE_ACK
        elif args.gate_base:
            team = BEFORE_GATE
        elif args.lookup_base:
            team = LOOKUP
        elif args.before_cache:
            team = BEFORE_CACHE
        elif args.before_slots:
            team = BEFORE_SLOTS
        elif args.before_memory:
            team = BEFORE_MEMORY
        kernels, image, sha = build(arch, work, out, args.candidate, team, args.layout_base)
        if args.save_seed:
            with image.open("rb") as disk, lzma.open(out / "seed.img.xz", "xb", preset=2) as saved:
                shutil.copyfileobj(disk, saved)
        writer = None
        for rnd, order in enumerate(permutations(kernels), 1):
            reads = READS if rnd % 2 else READS[:1] + READS[1:][::-1]
            writes = WRITES if rnd % 2 else WRITES[::-1]
            for i, cases in enumerate([reads] + [[w] for w in writes]):
                for slot, name in enumerate(order if i % 2 == 0 else order[::-1], 1):
                    log = out / f"{rnd}-{i}-{name}.log"
                    rows = sample(arch, name, kernels[name], image, sha, work, log, cases,
                                  retry_harts=args.lookup_base or args.before_memory or args.before_slots or args.before_cache)
                    for r in rows:
                        row = dict(arch=arch, round=rnd, slot=slot, variant=name,
                                   image=sha, log=log.name, receipt="")
                        row.update(r)
                        if writer is None:
                            writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                    f.flush()
            print(f"{arch} round {rnd}/6 PASS", flush=True)


if __name__ == "__main__":
    main()
