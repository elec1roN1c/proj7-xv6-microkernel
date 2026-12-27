"""Counterbalanced single-writer tail recheck for the two paired kernels."""
import argparse
import csv
from pathlib import Path
import re
from statistics import median
import subprocess
import tempfile

from run import HERE, build, require, sample
from run_pair import FULL_ACK, PREVIOUS_PAIR, SERIAL, audit, instrument


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--sector-ack", action="store_true")
    mode.add_argument("--matched", action="store_true")
    args = parser.parse_args()
    sector = args.matched or args.sector_ack
    arch, out = args.arch, args.out.resolve()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    out.mkdir(parents=True)
    order = ("previous", "candidate")
    pooled = {name: [] for name in order}
    p99 = {name: [] for name in order}
    with tempfile.TemporaryDirectory() as tmp, (out / "tail.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, fixture = build(arch, work, out, sha, sha if args.matched else SERIAL, paired=True,
                                        previous_pair=sha if args.matched else FULL_ACK if sector else PREVIOUS_PAIR,
                                        sector_ack=sector)
        instrument(arch, {k: kernels[k] for k in order}, out, order, sector)
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow("round name p95 p99 wr_operations wr_bytes wr_total_time_ns log".split())
        for i in range(1, 13):
            for name in order if i % 2 else order[::-1]:
                log = out / f"tail-{i}-{name}.log"
                row, = sample(arch, name, kernels[name], image, fixture, work, log,
                              [("write", 4, 1)], retry_harts=True)
                require(audit(row, name, work / "trial.img", order, True, sector) == 0, row)
                line, = re.findall(r"ticks((?: \d+)+)\n", log.read_text())
                ticks = sorted(map(int, line.split()))
                require(len(ticks) == 256 and ticks[0] > 0, log)
                pooled[name].extend(ticks)
                p99[name].append(ticks[253])
                writer.writerow([i, name, ticks[243], ticks[253], row["wr_operations"],
                                 row["wr_bytes"], row["wr_total_time_ns"], log.name])
                f.flush()
    for name in order:
        ticks = sorted(pooled[name])
        print(arch, name, "samples", len(ticks), "median_p99", median(p99[name]),
              "pooled_p99", ticks[(99*len(ticks)-1)//100])


if __name__ == "__main__":
    main()
