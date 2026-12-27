"""Offline check of both ACK widths, rejected destinations and shared descriptions."""
from pathlib import Path
import struct
import sys

from run_pair import MAGIC, WINDOWS, audit, records, require, scenarios, superblock, verify
from service.audit_root_write import RECEIPT, RECEIPT_OFFSET


def replay_slots(root, arch, sha):
    """Compare each slot transition against the previous 1 KiB superblock."""
    report = (root / "slots.log").read_text().splitlines()
    require(report[0] == f"{arch} {sha}" and report[-1] == "EXIT:0", root)
    d = root / "slots"
    check_slots(d, report, 512)
    names = [line.split()[1] for line in report if line.startswith(arch+" ") and " PASS" in line]
    require(names == ["f0", "f1", "s0", "s1", "legacy", "live0", "live1"], names)
    print(arch, "7 dual-slot cases, sector writes and stale ACK isolation PASS")


def check_slots(d, report, width):
    for name in ("f0", "f1", "s0", "s1", "live0", "live1"):
        case = d / name
        shared = name.startswith("s")
        live = name.startswith("live")
        expected = bytearray((case / ("pending.bin" if live else "ready.bin")).read_bytes())
        pair = records(expected)
        key = (1 << 32) + 1
        require(len(expected) == 1024 and pair[0] == (MAGIC, 1, key, pair[0][3], 0, 4, 4) and
                pair[1] == (MAGIC, 1, key+1 if shared else key+(1 << 32), pair[1][3],
                            4 if shared else 0, 3, 3) and (pair[0][3] == pair[1][3]) == shared, case)
        check_changes(case, name, report, expected, width)
    legacy = records(superblock(d / "legacy/disk.img"))
    require(legacy[0][:3] == (MAGIC, 2, (3 << 32)+1) and legacy[1] == (0,)*7, legacy)


def check_changes(case, name, report, expected, width):
    first = int(name[-1])
    shared = name.startswith("s")
    live = name.startswith("live")
    pair = records(expected)

    def check(phase, ops=None, size=None):
        require((case / (phase + ".bin")).read_bytes() == expected, (case, phase))
        if ops is not None:
            row = f"{name} {phase} writes {ops} bytes {size} {records(expected)}"
            require(report.count(row) == 1, row)

    pos = RECEIPT_OFFSET + first * RECEIPT.size
    if not live:
        check("full", 0, 0)
        expected[pos+4] = 2
        check("one", 1, width)
        check("duplicate", 0, 0)
    after = (case / ("replaced.bin" if live else "reuse.bin")).read_bytes()
    fresh = records(after)[first]
    require(fresh[3] not in (0, pair[0][3], pair[1][3]), case)
    seq = ((2 if shared else 3) << 32) + 1
    RECEIPT.pack_into(expected, pos, MAGIC, 1 if live else 2, seq, fresh[3], 0, 4, 4)
    if any(after[128:136]):
        key = seq >> 32
        struct.pack_into("<II", expected, 128, key, key ^ 0xffffffff)
    if live:
        check("replaced")
        check("stale")
        expected[pos+4] = 2
    else:
        check("reuse", 6, 6144 + width)
        check("resume")
        check("late", 0, 0)
    expected[RECEIPT_OFFSET + (1-first)*RECEIPT.size + 4] = 2
    if live:
        check("final")
    else:
        check("both", 1, width)
    require(superblock(case / "disk.img") == expected, case)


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
        if (root / arch / "slots.log").exists():
            replay_slots(root / arch, arch, sha)


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
