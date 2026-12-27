"""Compare three kernels on one warm disk, with per-open guest clock samples."""
import argparse
import csv
from itertools import permutations
import json
from pathlib import Path
import re
import shutil
import socket
from statistics import median
import subprocess
import tempfile
import time

from bench import build, counters, digest, request, require
from baseline_compare.run import boot

COUNT = 1024
MOUNTS = (("ext2", "/mnt", 2), ("fat32", "/fat", 3))
CASES = {(fs, depth, clients): (prefix + "/d" * (depth - 1) + "/q", chr(97 + 2*i + (depth == 6)))
         for i, (fs, prefix, _) in enumerate((("xv6", "", 1), *MOUNTS))
         for depth in (1, 6) for clients in (1, 2)}


def mount(g, seed=False):
    g.wait_for(b"\n$ ")
    for fs, prefix, dev in MOUNTS:
        if seed:
            g.shell(f"mkdir {prefix}")
        require(f"mount: {fs} on {prefix} dev {dev}".encode() in g.shell(f"mount {fs} {prefix}"), g.serial)
    if seed:
        require(b"seeded\n" in g.shell("lookup seed"), g.serial)


def measure(g, stream, case):
    path, byte = CASES[case]
    start = len(g.output)
    g.proc.stdin.write(f"lookup {path} {byte} {case[2]}\n".encode())
    g.proc.stdin.flush()
    g.wait_for(b"READY\n", start)
    before = counters(stream)
    pos = len(g.output)
    begin = time.monotonic_ns()
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"!", pos)
    duration = time.monotonic_ns() - begin
    after = counters(stream)
    require(before == after, f"unexpected disk I/O in {g.serial}: {before} -> {after}")
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"\n$ ", pos)
    output = g.output[pos:].replace(b"\r", b"")
    require(b"verified\n$ " in output and b"FAIL" not in g.output, g.serial)
    require(output.count(b"overlap ") == case[2] - 1, g.serial)
    raw, = re.findall(rb"(?m)^[0-9a-f]+$", output)
    require(len(raw) == COUNT * 8, g.serial)
    samples = sorted(int(raw[j:j+8], 16) for j in range(0, len(raw), 8))
    require(len(samples) == COUNT and min(samples) > 0, g.serial)
    ranks = [samples[(COUNT * p - 1) // 100] for p in (50, 95, 99)]
    return (duration, *ranks, before["rd_operations"], after["rd_operations"],
            before["wr_operations"], after["wr_operations"])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=["riscv", "loongarch"])
    for key in ("before", "inline", "cache"):
        ap.add_argument(key)
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    versions = {k: subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                getattr(args, k) + "^{commit}"], text=True).strip() for k in ("before", "inline", "cache")}
    rows = []
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(("round", "version", "backend", "depth", "clients", "host_ns", "p50", "p95",
                         "p99", "reads_before", "reads_after", "writes_before", "writes_after"))
        work = Path(tmp)
        kernels = {k: build(work, out, args.arch, k, v, depth=True) for k, v in versions.items()}
        image = work / "before/src/fs.img"
        with boot(args.arch, kernels["before"], image, out / "seed.log", retry_harts=True) as g:
            mount(g, True)
        hashes = {k: digest(v) for k, v in kernels.items()}
        hashes.update(image=digest(image), program=digest(work / "before/src/user/_lookup"))
        (out / "identity.json").write_text(json.dumps(dict(arch=args.arch, versions=versions, hashes=hashes,
                                                       cpus=3, count=COUNT), indent=2))
        for i, order in enumerate(permutations(versions)):
            cases = list(CASES)
            cases = cases[2*i:] + cases[:2*i]
            for label in order:
                log, disk = out / f"{i}-{label}.log", work / "run.img"
                sock = work / f"{i}-{label}.sock"
                shutil.copyfile(image, disk)
                require(digest(disk) == hashes["image"], log)
                with boot(args.arch, kernels[label], disk, log, True, hashes["image"], qmp=sock) as g:
                    mount(g)
                    with socket.socket(socket.AF_UNIX) as client:
                        client.connect(str(sock))
                        with client.makefile("rwb", buffering=0) as stream:
                            require("QMP" in json.loads(stream.readline()), log)
                            request(stream, "qmp_capabilities")
                            for case in cases:
                                row = (i, label, *case, *measure(g, stream, case))
                                rows.append(row)
                                writer.writerow(row)
                                f.flush()
                print(args.arch, i, label, "PASS", flush=True)
    with (out / "summary.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(("backend", "depth", "clients", "version", "ops_s", "p50", "p95", "p99"))
        for case in CASES:
            for label in versions:
                batch = [r for r in rows if r[1:5] == (label, *case)]
                require(len(batch) == 6, case)
                ops = median(COUNT * 1e9 / r[5] for r in batch)
                writer.writerow((*case, label, round(ops, 2), *(median(r[j] for r in batch) for j in (6, 7, 8))))


if __name__ == "__main__":
    main()
