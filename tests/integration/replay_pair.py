"""Offline check of both ACK widths, rejected destinations and shared descriptions."""
from pathlib import Path
import sys

from run_pair import WINDOWS, audit, records, require, scenarios, superblock, verify


def replay(root):
    sha = (root / "version").read_text().splitlines()[0]
    for arch in ("riscv", "loongarch"):
        for mode in ("whole", "sector"):
            d = root / arch / mode
            sector = mode == "sector"
            report = d.with_suffix(".log").read_text()
            require(report.startswith(f"{arch} {sha}\n") and report.endswith("EXIT:0\n"), d)
            cases = scenarios(False, sector, True)
            for cut in cases:
                verify(arch, None, d / cut, cut, sector_ack=sector, placement=True)
            for i, stop in [(0, "normal")] + [(i, w) for i in (1, 2) for w in WINDOWS]:
                case = d / f"shared-{i}-{stop}"
                audit(arch, None, case, "shared", i, stop, (case / "run.log").read_text())
                require(records(superblock(case / "disk.img"))[1] == (0,)*7, case)
            print(arch, mode, len(cases), "pair cases and 7 shared controls PASS")


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
