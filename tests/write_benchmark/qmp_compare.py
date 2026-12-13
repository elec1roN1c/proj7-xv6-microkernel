"""Interleave uninstrumented single-writer pairs and collect QEMU block accounting."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import shutil
import socket
import tempfile
import time

from compare import audit
from run import Guest, build, receipt_bytes


def query(stream, command):
    stream.write(json.dumps({"execute": command}).encode() + b"\n")
    while True:
        result = json.loads(stream.readline())
        if "event" not in result:
            if "error" in result:
                raise RuntimeError(result["error"])
            return result["return"]


def stats(stream):
    device, = [d for d in query(stream, "query-blockstats") if d["device"] == "x0"]
    s = device["stats"]
    return {key: s[key] for key in ("wr_operations", "wr_bytes", "wr_total_time_ns",
                                    "rd_operations", "rd_total_time_ns", "flush_operations",
                                    "flush_total_time_ns")}


def sample(arch, kernel, fixture, work, logs):
    disk = work / "trial.img"
    shutil.copyfile(fixture, disk)
    sock = work / "qmp"
    with Guest(arch, kernel, disk, logs.with_suffix(".log"), cpus=3, qmp=sock) as g:
        g.wait_for(b"\n$ ")
        if g.shell("writebench prepare") != b"writebench prepare\nwritebench: prepared\n$ ":
            raise ValueError("prepare failed")
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                if "QMP" not in json.loads(stream.readline()):
                    raise ValueError("missing QMP greeting")
                query(stream, "qmp_capabilities")
                before = stats(stream)
                start = time.monotonic_ns()
                reply = g.shell("writebench run 1")
                ns = time.monotonic_ns() - start
                after = stats(stream)
    if not re.fullmatch(rb"writebench run 1\nwritebench: clients=1 writes=256 bytes=1024 ticks=\d+\n\$ ", reply):
        raise ValueError(reply)
    delta = {key: after[key] - before[key] for key in before}
    if delta["wr_operations"] != 2560 or delta["wr_bytes"] != 2560 * 1024:
        raise ValueError(delta)
    receipt = receipt_bytes(disk)
    with Guest(arch, kernel, disk, logs.with_suffix(".reboot.log"), cpus=3) as g:
        g.wait_for(b"\n$ ")
        if g.shell("writebench check 1") != b"writebench check 1\nwritebench: verified clients=1\n$ ":
            raise ValueError("cold check failed")
    audit(disk, receipt, "B", 1)
    return dict(host_ns=ns, **delta, receipt=receipt.hex())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("arch", choices=("riscv", "loongarch"))
    p.add_argument("base")
    p.add_argument("candidate")
    p.add_argument("out", type=Path)
    args = p.parse_args()
    args.out.mkdir(parents=True)
    print("CPU affinity", sorted(os.sched_getaffinity(0)), flush=True)
    with tempfile.TemporaryDirectory() as tmp, (args.out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        builds = {label: build(args.arch, ref, work / label, args.out / (label + ".build.log"))
                  for label, ref in (("base", args.base), ("fifo", args.candidate))}
        writer = None
        for rnd in range(1, 11):
            for label in (("base", "fifo") if rnd % 2 else ("fifo", "base")):
                sha, kernel, fixture, digest = builds[label]
                results = sample(args.arch, kernel, fixture, work, args.out / f"{rnd}-{label}")
                row = dict(arch=args.arch, round=rnd, variant=label, sha=sha, image=digest, **results)
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=row.keys(), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
            print(f"pair {rnd}/10 verified", flush=True)


if __name__ == "__main__":
    main()
