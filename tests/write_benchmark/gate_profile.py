"""Check the ordering of four-byte root writes from two concurrent clients."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import re
import tempfile

from compare import audit
from run import build, measure

HERE = Path(__file__).resolve().parent
SAMPLE = re.compile(r"^wbphase gate (\d+) (\d+) (\d+) (\d+) (\d+) (\d+)$", re.M)


def parse(log):
    rows = [tuple(map(int, row)) for row in SAMPLE.findall(log.read_text())]
    if len(rows) != 260 or len({row[0] for row in rows[:4]}) != 1:
        raise ValueError("expected four setup and 256 measured writes")
    setup = rows[0][0]
    rows = rows[4:]
    clients = Counter(row[0] for row in rows)
    if setup in clients or sorted(clients.values()) != [128, 128]:
        raise ValueError("expected two new writer processes")
    if sorted(row[1] for row in rows) != list(range(4, 260)):
        raise ValueError("missing or duplicate arrival")
    last = 0
    for expected, (_, _, grant, start, admitted, end) in enumerate(rows, 4):
        if grant != expected or not start <= admitted < end or admitted < last:
            raise ValueError("inconsistent gate clock or grant sequence")
        last = end
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--require-fifo", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="gate-profile-") as tmp:
        work = Path(tmp)
        sha, kernel, fixture, _ = build(args.arch, args.candidate, work, out / "build.log",
                                        HERE / "gate-probe.patch")
        disk = work / "trial.img"
        with (out / "samples.csv").open("w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["sha", "arch", "round", "pid", "arrival", "grant",
                             "start_ticks", "admit_ticks", "end_ticks"])
            for rnd in range(1, 6):
                logs = out / f"dual-{rnd}"
                receipt = logs.with_suffix(".receipt")
                measure(args.arch, kernel, fixture, disk, logs, 2, receipt, phase_profile=True)
                audit(disk, receipt.read_bytes(), "B", 2)
                rows = parse(logs.with_suffix(".log"))
                writer.writerows([sha, args.arch, rnd, *row] for row in rows)
                f.flush()
                bypass = max(row[2] - row[1] for row in rows)
                print(f"{args.arch} {sha[:7]} round {rnd}: max bypass {bypass}", flush=True)
                if args.require_fifo and bypass:
                    raise ValueError("writer admitted out of order")


if __name__ == "__main__":
    main()
