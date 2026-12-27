"""Compare console output on three unmodified kernels. Run after the file trials."""
import argparse
import csv
import io
from itertools import permutations
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time

from run import BASE, Guest, HERE, digest, require

VERSIONS = dict(buaa=BASE, queued="664d1c00b7b196e108e1cbc1244c100f76642d00",
                main="317eafe9b36889fd4f49fb24c5d67688ef478528")
PAYLOAD = bytes(97 + i % 26 for i in range(4095)) + b"!"


def build(arch, work, out):
    kernels = {}
    for name, sha in VERSIONS.items():
        data = subprocess.check_output(["git", "archive", sha, "src"], cwd=HERE.parents[1])
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(work / name, filter="data")
        src = work / name / "src"
        cmd = ["make", "-j4", f"ARCH={arch}", "kernel/kernel"]
        if name == "buaa":
            shutil.copyfile(HERE / "uartbench.c", src / "user/uartbench.c")
            cmd += ["UPROGS=user/_init user/_sh user/_uartbench", "fs.img"]
            image = src / "fs.img"
        with (out / f"{name}.build.log").open("wb") as log:
            subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        kernels[name] = src / "kernel/kernel"
    hashes = {k: digest(p) for k, p in kernels.items()}
    hashes["image"] = digest(image)
    hashes["binary"] = digest(image.parent / "user/_uartbench")
    config = dict(arch=arch, versions=VERSIONS, cpus=sorted(os.sched_getaffinity(0)), hashes=hashes)
    (out / "build.json").write_text(json.dumps(config, indent=2) + "\n")
    return kernels, image, hashes["image"]


def measure(g, chunk, program="uartbench"):
    pos = len(g.output)
    cmd = f"{program} {chunk}\n".encode()
    g.proc.stdin.write(cmd)
    g.proc.stdin.flush()
    g.wait_for(b"READY\n", pos)
    require(g.output[pos:] == cmd + b"READY\n", g.serial)
    pos = len(g.output)
    start = time.monotonic_ns()
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"!", pos)
    elapsed = time.monotonic_ns() - start
    g.wait_for(b"\n$ ", pos)
    match = re.fullmatch(rb"\n" + PAYLOAD + rb"\nticks (\d+)\n\$ ", g.output[pos:])
    require(match, f"wrong echo, payload, tick count or prompt in {g.serial}")
    return elapsed, int(match[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, sha = build(arch, work, out)
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow("arch round slot variant image log chunk bytes calls host_ns guest_ticks".split())
        orders = list(permutations((1, 32, 256)))
        for rnd, order in enumerate(permutations(kernels), 1):
            for slot, name in enumerate(order, 1):
                disk = work / "trial.img"
                shutil.copyfile(image, disk)
                require(digest(disk) == sha, "image mismatch")
                log = out / f"{rnd}-{name}.log"
                with Guest(arch, kernels[name], disk, log, cpus=3) as g:
                    g.wait_for(b"\n$ ")
                    for chunk in orders[rnd-1]:
                        ns, ticks = measure(g, chunk)
                        writer.writerow([arch, rnd, slot, name, sha, log.name, chunk,
                                         len(PAYLOAD), len(PAYLOAD)//chunk, ns, ticks])
                        print(log.name, chunk, ns, ticks, flush=True)
                    f.flush()


if __name__ == "__main__":
    main()
