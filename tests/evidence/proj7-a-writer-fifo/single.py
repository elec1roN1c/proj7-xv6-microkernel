"""Paired RISC-V diagnosis with gate and journal probes in the same temporary kernel."""
import argparse
import csv
from pathlib import Path
import sys
import tempfile

BENCH = Path(__file__).resolve().parents[2] / "write_benchmark"
sys.path.insert(0, str(BENCH))
from compare import audit
from gate_profile import SAMPLE
from phase_profile import PHASE
from run import build, measure


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="gate-phase-") as tmp:
        work = Path(tmp)
        patch = work / "both.patch"
        patch.write_bytes((BENCH / "gate-probe.patch").read_bytes() +
                          (BENCH / "phase-probe.patch").read_bytes())
        builds = {label: build("riscv", ref, work / label, args.out / f"{label}.build.log", patch)
                  for label, ref in (("base", args.base), ("fifo", args.candidate))}
        disk = work / "trial.img"
        with (args.out / "samples.csv").open("w", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(["round", "variant", "sha", "wait", "held", "write", "ack", "commit", "receipt"])
            for rnd in range(1, 6):
                for label in (("base", "fifo") if rnd % 2 else ("fifo", "base")):
                    sha, kernel, fixture, _ = builds[label]
                    logs = args.out / f"{label}-{rnd}"
                    receipt = logs.with_suffix(".receipt")
                    measure("riscv", kernel, fixture, disk, logs, 1, receipt, phase_profile=True)
                    raw = receipt.read_bytes()
                    audit(disk, raw, "B", 1)
                    log = logs.with_suffix(".log").read_text()
                    rows = [tuple(map(int, r)) for r in SAMPLE.findall(log)][4:]
                    phases = [tuple(map(int, r)) for r in PHASE.findall(log)]
                    if (len(rows) != 256 or len({r[0] for r in rows}) != 1 or
                            any(a != i or g != i or not s <= t < e
                                for i, (_, a, g, s, t, e) in enumerate(rows, 4))):
                        raise ValueError("unexpected single-writer trace")
                    if [(p[0], p[1], p[4], p[5]) for p in phases] != [
                            (0, 256, 256, 512), (1, 256, 256, 256)]:
                        raise ValueError("unexpected WRITE or ACK transaction count")
                    wait = sum(r[4] - r[3] for r in rows)
                    held = sum(r[5] - r[4] for r in rows)
                    w.writerow([rnd, label, sha, wait, held, phases[0][2], phases[1][2],
                                sum(p[3] for p in phases), raw.hex()])
                    f.flush()
                print(f"paired single-writer round {rnd}/5 verified", flush=True)


if __name__ == "__main__":
    main()
