"""Replay the real paired submissions, independent receipts and reboot handoff."""
from pathlib import Path
import re
import sys

from replay_pair import (WINDOWS, audit, check_changes, check_slots, records, require,
                         scenarios, superblock, verify)


def sections(path, sha, arches):
    text = path.read_text()
    require(text.endswith("EXIT:0\n"), path)
    parts = re.split(r"^(riscv|loongarch) ([0-9a-f]{40})\n", text, flags=re.M)
    require(not parts[0] and parts[1::3] == arches and parts[2::3] == [sha]*len(arches), path)
    return parts[3::3]


def flags(d, mode):
    sector = mode in ("sector", "oldsector", "narrow")
    joint = mode not in ("old", "oldsector")
    fold = mode in ("narrow", "fold", "wide")
    expected = {"DUAL_RECEIPTS", "PAIR_WRITES"}
    if sector:
        expected.add("SECTOR_ACK")
    if joint:
        expected.add("PAIR_ACK")
    if fold:
        expected.add("FOLD_ACK")
    build = (d / "build.log").read_text().splitlines()
    for source in ("kernel/fswrite.c", "kernel/log.c", "user/svcfs.c", "user/svcblock.c"):
        lines = [l for l in build if l.endswith(" " + source) and " -c " in l]
        require(lines and all(set(re.findall(r"-DPROJ7_(\w+)", l)) == expected for l in lines), (d, source))
    return sector, joint, fold


def check_pairs(d, arch, mode, report):
    sector, joint, fold = flags(d, mode)
    names = scenarios(False, sector, True, joint, fold)
    for cut in names:
        verify(arch, None, d / cut, cut, False, sector, True, joint, fold)
    for i, stop in [(0, "normal")] + [(i, w) for i in (1, 2) for w in WINDOWS]:
        name = f"shared-{i}-{stop}"
        case = d / name
        audit(arch, None, case, "shared", i, stop, (case / "run.log").read_text())
        require(records(superblock(case / "disk.img"))[1] == (0,)*7, case)
        names.append(name)
    expected = names.copy()
    for cut in ("commit", "ack"):
        if cut in names:
            expected.insert(expected.index(cut), "reuse-" + cut)
    require(re.findall(rf"^{arch} (\S+) PASS$", report, re.M) == expected, (arch, mode))
    require({p.name for p in d.iterdir() if p.is_dir()} == set(names), d)
    print(arch, mode, len(names), "pair and shared scenarios PASS")
    return len(names)


def resume(d, arch, mode, report):
    sector, joint, fold = flags(d, mode)
    width = 512 if sector else 1024
    chunks = report.split("\nresume ")
    require(len(chunks) == 7, d)
    check_slots(d, chunks[0].splitlines(), width)
    verify(arch, None, d / "pair", "ok", False, sector, True, joint, fold)
    initial = superblock(d / "pair/confirm.img")
    left_first = records(initial)[0][5] == 4
    for k, text in enumerate(chunks[1:]):
        point = ("confirm", "receipt-only", "clear-only")[k//2]
        first = str(k % 2)
        case = d / (point + "-" + first)
        code = ("f" if left_first else "r") + first
        require(text.startswith(f"{point} {code}\n") and f"{arch} {case.name} PASS" in text.splitlines(), case)
        require((case / "ready.bin").read_bytes() == initial, case)
        check_changes(case, code, text.splitlines(), bytearray(initial), width)
        for step in ("start", "finish"):
            trace = (case / (step + ".log")).read_text()
            require(f"$ journalrecover {code} {step}\n" in trace and trace.endswith("slots PASS\n$ "), case)
            if step == "start":
                (a, b), = re.findall(r"^slots service (\d+) -> (\d+)$", trace, re.M)
                require(a != b, case)
        require((case / "final.log").read_bytes().endswith(
            b"$ cat left right fresh\nAAAA456789XYBBB3456789XYNEXT456789XY\n$ "), case)
    print(arch, mode, "7 slot scenarios and 6 post-crash resumptions PASS")


def replay(root):
    sha, tree = (root / "version").read_text().splitlines()
    require(re.fullmatch("[a-f0-9]{40}", tree), tree)
    modes = ["narrow", "fold", "sector", "joint", "old", "oldsector"]
    arches = ["loongarch"]*len(modes) + ["riscv"]*len(modes)
    reports = sections(root / "cases/allpairs4.log", sha, arches)
    count = 0
    for arch, mode, report in zip(arches, modes*2, reports, strict=True):
        count += check_pairs(root / "cases" / f"{arch}-{mode}", arch, mode, report)
    for log, jobs in (("slot4la", [("loongarch", "narrow")]),
                      ("slots4b", [("riscv", "narrow"), ("riscv", "wide"), ("loongarch", "wide")])):
        reports = sections(root / "slots" / (log + ".log"), sha, [a for a, _ in jobs])
        for (arch, mode), report in zip(jobs, reports, strict=True):
            resume(root / "slots" / f"{arch}-{mode}", arch, mode, report)
    require(count == 272, count)
    print(sha, count, "paired/shared, 28 slot checks, 24 resumptions PASS")


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
