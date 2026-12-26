"""Compare warm read-only open/close batches using one disk and unmodified kernels."""
import argparse
import csv
import io
import json
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import tarfile
import tempfile
import time

from run import HERE, Guest, fixture
from baseline_compare.run import counters, digest, request, require

COUNT = 2048
CASES = {"xv6": "/README x", "ext2": "/mnt/abcdefghijklmn E", "fat32": "/fat/longfilename.txt f"}


def measure(g, stream, case):
    start = len(g.output)
    g.proc.stdin.write(f"lookup {CASES[case]} {COUNT}\n".encode())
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
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"\n$ ", pos)
    require(b"verified\n$ " in g.output[pos:] and b"FAIL" not in g.output, g.serial)
    require(before == after, f"unexpected disk I/O in {g.serial}: {before} -> {after}")
    return (duration, before["rd_operations"], after["rd_operations"],
            before["wr_operations"], after["wr_operations"])


def build(work, out, arch, label, sha, instrument=None, *, depth=False, program=None):
    tree = subprocess.check_output(["git", "archive", sha, "src"])
    with tarfile.open(fileobj=io.BytesIO(tree)) as t:
        t.extractall(work / label, filter="data")
    src = work / label / "src"
    if instrument:
        instrument(src, label)
    make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={arch}"]
    target = "kernel/kernel-depth" if depth else "kernel/kernel"
    with (out / f"{label}.build").open("wb") as log:
        subprocess.run([*make, target], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        if label == "before":
            shutil.copyfile(program or HERE / ("depth.c" if depth else "bench.c"), src / "user/lookup.c")
            subprocess.run([*make, "ext2.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            fixture(src)
            subprocess.run([*make, "fs.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    return src / target


def trial(work, out, arch, i, label, kernel, image, image_hash, cases):
    log, disk = out / f"{i}-{label}.log", work / "run.img"
    sock = work / f"{i}-{label}.sock"
    shutil.copyfile(image, disk)
    require(digest(disk) == image_hash, log)
    with Guest(arch, kernel, disk, log, cpus=1, qmp=sock) as g:
        g.wait_for(b"\n$ ")
        for backend, path, dev in (("ext2", "/mnt", 2), ("fat32", "/fat", 3)):
            g.shell(f"mkdir {path}")
            response = g.shell(f"mount {backend} {path}")
            require(f"mount: {backend} on {path} dev {dev}".encode() in response, log)
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), log)
                request(stream, "qmp_capabilities")
                for case in cases:
                    yield (i, label, case, COUNT, *measure(g, stream, case))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=["riscv", "loongarch"])
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    versions = {label: subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                getattr(args, label) + "^{commit}"], text=True).strip() for label in ("before", "after")}
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        kernels = {k: build(work, out, args.arch, k, v) for k, v in versions.items()}
        image = work / "before/src/fs.img"
        hashes = {k: digest(v) for k, v in kernels.items()}
        hashes["image"] = digest(image)
        hashes["program"] = digest(work / "before/src/user/_lookup")
        (out / "identity.json").write_text(json.dumps(dict(arch=args.arch, versions=versions,
                                              hashes=hashes, cpus=1), indent=2))
        for i in range(6):
            cases = list(CASES)
            cases = cases[i % 3:] + cases[:i % 3]
            for label in (("after", "before") if i % 2 else ("before", "after")):
                for row in trial(work, out, args.arch, i, label, kernels[label], image, hashes["image"], cases):
                    rows.append(row)
                    print(args.arch, *row, flush=True)
    with (out / "samples.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(("pair", "version", "backend", "calls", "host_ns", "reads_before", "reads_after",
                         "writes_before", "writes_after"))
        writer.writerows(rows)
    for case in CASES:
        samples = [[r[4] / (r[3] * 1000) for r in rows if r[1:3] == (v, case)] for v in versions]
        before, after = map(statistics.median, samples)
        print(f"{args.arch} {case} median us: {before:.2f} -> {after:.2f} ({after / before:.2f}x)")


if __name__ == "__main__":
    main()
