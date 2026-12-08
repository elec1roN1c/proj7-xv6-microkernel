"""Measure WRITE and ACK exchanges and their nonempty journal commits in a test kernel."""
import argparse
import csv
from pathlib import Path
import re
import tempfile

from compare import audit
from run import build, measure

HERE = Path(__file__).resolve().parent
PHASE = re.compile(r"^wbphase ([01]) calls (\d+) elapsed (\d+) commit (\d+) tx (\d+) blocks (\d+)$", re.M)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--candidate", required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="proj7-wbphase-") as tmp:
        work = Path(tmp)
        sha, kernel, fixture, digest = build(args.arch, args.candidate, work,
                                             out / "build.log", HERE / "phase-probe.patch")
        disk = work / "trial.img"
        with (out / "samples.csv").open("w", newline="") as data:
            writer = csv.writer(data, lineterminator="\n")
            writer.writerow(["arch", "sha", "fixture_sha256", "round", "clients", "phase",
                             "calls", "elapsed_ticks", "commit_ticks", "transactions", "logged_blocks",
                             "host_ns", "receipt_hex"])
            for rnd in range(1, 6):
                for clients in ((1, 2) if rnd % 2 else (2, 1)):
                    logs = out / f"round-{rnd}-{clients}"
                    receipt = logs.with_suffix(".receipt")
                    _, ns = measure(args.arch, kernel, fixture, disk, logs, clients, receipt,
                                    phase_profile=True)
                    raw = receipt.read_bytes()
                    audit(disk, raw, "B", clients)
                    rows = PHASE.findall(logs.with_suffix(".log").read_text())
                    if [row[0] for row in rows] != ["0", "1"]:
                        raise ValueError(f"missing or duplicate phase summaries: {logs}")
                    for phase, calls, elapsed, commit, tx, blocks in rows:
                        if int(calls) != 256 or not 0 < int(commit) <= int(elapsed) or int(tx) == 0:
                            raise ValueError(f"invalid phase counters: {logs}")
                        writer.writerow([args.arch, sha, digest, rnd, clients,
                                         ("WRITE", "ACK")[int(phase)], calls, elapsed, commit,
                                         tx, blocks, ns, raw.hex()])
                    data.flush()
                print(f"{args.arch} round {rnd}/5 verified", flush=True)


if __name__ == "__main__":
    main()
