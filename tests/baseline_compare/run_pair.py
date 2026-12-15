"""Balanced BUAA / serial / paired 4-byte overwrites. Separate latency kernels."""
import argparse
import csv
from itertools import permutations
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from statistics import median

from run import HERE, build, digest, require, sample
from write_phases import CLOCK, patch

SERIAL = "cfa1f8876c5649301bf0df8399ec105d596ee22e"
FLAGS = "CPPFLAGS=-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES"


def instrument(arch, kernels, out):
    # One VM per batch. Only print once the last filewrite has returned.
    for name, kernel in kernels.items():
        src = kernel.parents[1]
        patch(src / "kernel/sysfile.c", [
            ("uint64\nsys_write(void)", CLOCK + "\nuint64\nsys_write(void)"),
            ("  return filewrite(f, p, n);", r'''  static uint64 samples[256];
  static int count;
  if(n == 1 && count == 256 && !strncmp(myproc()->name, "pairbench", 16)){
    printf("ticks");
    for(int i = 0; i < count; i++)
      printf(" %lu", samples[i]);
    printf("\n");
    count = 0;
  }
  if(f->type == FD_INODE && n == 4 && !strncmp(myproc()->name, "pairbench", 16)){
    uint64 start = stamp();
    int result = filewrite(f, p, n);
    uint64 elapsed = stamp() - start;
    int idx = __sync_fetch_and_add(&count, 1);
    if(idx >= 256)
      panic("latency count");
    samples[idx] = elapsed;
    return result;
  }
  return filewrite(f, p, n);''')])
        cmd = ["make", "-j4", f"ARCH={arch}", "kernel/kernel"]
        if name == "candidate":
            cmd.append(FLAGS)
        with (out / f"{name}.latency.build.log").open("wb") as log:
            subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    (out / "latency.json").write_text(json.dumps({k: digest(v) for k, v in kernels.items()}, indent=2))


def audit(row, name, disk):
    calls = row["calls"]
    with disk.open("rb") as f:
        f.seek(1024+96)
        second = f.read(32)
    row["second"] = second.hex()
    if name == "buaa":
        require(second == bytes(32), row)
        return 0
    # A solo commit writes 7 KiB in 6 requests. Two different data blocks,
    # a shared receipt block and two ACKs write 10 KiB in 10 requests.
    pairs = (calls*7*1024 - row["wr_bytes"]) // 4096
    require(0 <= pairs <= calls//2 and row["wr_bytes"] == (calls*7-4*pairs)*1024
            and row["wr_operations"] == calls*6-2*pairs, row)
    if pairs:
        require(name == "candidate" and row["clients"] == 2, row)
        magic, state, rid, ino, off, n, result = struct.unpack("<IIQIIIi", second)
        require((magic, state, n, result) == (0x31525746, 2, 4, 4) and rid >> 32
                and ino > 1 and pairs <= (rid & 0xffffffff) <= calls//2
                and off == ((rid & 0xffffffff)-1)*4, row)
    else:
        require(second == bytes(32), row)
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, fixture = build(arch, work, out, sha, SERIAL, paired=True)
        for name in kernels:
            log = (out / f"{name}.build.log").read_text()
            for flag in FLAGS.split("=")[1].split():
                require((flag in log) == (name == "candidate"), (name, flag))
        writer = None
        for phase in ("speed", "latency"):
            if phase == "latency":
                instrument(arch, kernels, out)
            for number, order in enumerate(permutations(kernels), 1):
                for clients in (1, 2) if number % 2 else (2, 1):
                    for name in order:
                        log = out / f"{phase}-{number}-{clients}-{name}.log"
                        row, = sample(arch, name, kernels[name], image, fixture, work, log,
                                      [("write", 4, clients)], retry_harts=True)
                        row.update(phase=phase, round=number, name=name, log=log.name,
                                   pairs=audit(row, name, work / "trial.img"), ops="", p95="", p99="")
                        if phase == "speed":
                            row["ops"] = round(row["calls"]*1e9/row["host_ns"], 2)
                        else:
                            ticks, = re.findall(r"ticks((?: \d+)+)\n", log.read_text())
                            values = sorted(map(int, ticks.split()))
                            require(len(values) == 256 and values[0] > 0, log)
                            row["p95"], row["p99"] = values[243], values[253]
                        if writer is None:
                            writer = csv.DictWriter(f, list(row), lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                        f.flush()

    with (out / "samples.csv").open() as f:
        rows = list(csv.DictReader(f))
    for clients in ("1", "2"):
        for name in kernels:
            group = [r for r in rows if r["clients"] == clients and r["name"] == name]
            require(len(group) == 12, name)
            stats = {k: median(float(r[k]) for r in group if r[k]) for k in ("ops", "p95", "p99")}
            for phase in ("speed", "latency"):
                pairs = sum(int(r["pairs"]) for r in group if r["phase"] == phase)
                if name == "candidate" and clients == "2":
                    require(pairs > 0, "no spontaneous pairs")
                stats[phase + "_pairs"] = pairs
            print(arch, clients, name, stats)


if __name__ == "__main__":
    main()
