"""Replay the real paired submissions, independent receipts and reboot handoff."""
from pathlib import Path
import re
import sys

from replay_pair import (WINDOWS, audit, check_changes, check_slots, records, require,
                         scenarios, superblock, verify)
from run_cancel import CASES, verify as verify_cancel
from file_block_handoff.run import audit_case
from redo_growth.audit import audit as check_redo
from release.verify_matrix import verify as verify_matrix
from service.audit_root_write import audit as check_root
from stall.run import audit as check_stall


def sections(path, sha, arches):
    text = path.read_text()
    require(text.endswith("EXIT:0\n"), path)
    parts = re.split(r"^(riscv|loongarch) ([0-9a-f]{40})\n", text, flags=re.M)
    require(not parts[0] and parts[1::3] == arches and parts[2::3] == [sha]*len(arches), path)
    return parts[3::3]


def flags(d, mode):
    sector = mode in ("sector", "oldsector", "narrow")
    joint = mode not in ("default", "old", "oldsector")
    fold = mode in ("narrow", "fold", "wide")
    expected = set() if mode == "default" else {"DUAL_RECEIPTS", "PAIR_WRITES"}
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


def integration(d, arch, mode, sha):
    require((d / "revision.txt").read_text().strip() == f"{arch} {sha}" and
            (d / "root/candidate.txt").read_text().strip() == sha, d)
    run = (d.parent / (arch + ".log")).read_text()
    require(run.startswith("HEAD=" + sha + " FLAGS=") and run.endswith("EXIT:0\n") and
            f"{arch} integration checks PASS." in run, d)
    for job in ("root", "block", "redo-growth", "redo-extent", "stall", "stall-page"):
        flags(d / job, mode)
    for case, cut in (("before", "before"), ("observed", "commit"), ("ack", "ack")):
        check_root(d / "root" / case, cut)
    for case, target in (("control", 0), ("log-data", 3), ("log-header", 2),
                         ("home-receipt", 1), ("ack-before", 1), ("ack-after", 1)):
        audit_case(arch, d / "block" / case, target)
    check_redo(d / "redo-growth")
    check_redo(d / "redo-extent", extent=True)
    check_stall(d / "stall")
    check_stall(d / "stall-page", page=True)
    print(arch, mode, "write boundaries and recovery PASS")


def builds(root, sha):
    wide = "-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES -DPROJ7_PAIR_ACK -DPROJ7_FOLD_ACK"
    narrow = wide + " -DPROJ7_SECTOR_ACK"
    for mode, options in (("matrix", ""), ("wide", wide), ("narrow", narrow)):
        d = root / mode
        require((d / "version").read_bytes() == (root / "version").read_bytes(), d)
        verify_matrix(d)
        lines = (root / (mode + ".log")).read_text().splitlines()
        require(lines[0] == "CPPFLAGS=" + options and lines[-1] == "EXIT:0", d)
        tickets = (root / "tickets").is_dir()
        if tickets:
            require(lines[1] == "source " + " ".join((root / "version").read_text().split()) and
                    lines[2:5] == lines[-4:-1] and lines[4] == "PASS 30/30 suites", d)
            rows = iter(lines[5:-4])
        else:
            require(lines[-2] == "30 passes", d)
            rows = iter(lines[4:-2])
        for case in (d / "list").read_text().split():
            digest, name = next(rows).split()
            require(re.fullmatch("[0-9a-f]{64}", digest) and name == case + "/src/kernel/kernel", case)
            if options and tickets:
                for symbol in ("sys_fs_ticket", "log_write_ack"):
                    require(re.fullmatch("[0-9a-f]{16} " + symbol, next(rows)), case)
            elif options:
                require(next(rows) == "log_write_ack", case)
        require(not list(rows), d)
    for arch in ("loongarch", "riscv"):
        model = root / "model" / arch
        require((model / "revision").read_text().strip() == sha, arch)
        flags(model, "narrow")
        integration(root / arch, arch, "default", sha)
        for mode in ("wide", "narrow"):
            integration(root / "integration" / mode / arch, arch, mode, sha)


def replay(root):
    sha, tree = (root / "version").read_text().splitlines()
    require(re.fullmatch("[a-f0-9]{40}", tree), tree)
    builds(root, sha)
    modes = ["narrow", "fold", "sector", "joint", "old", "oldsector"]
    arches = ["loongarch"]*len(modes) + ["riscv"]*len(modes)
    reports = sections(root / "cases/run.log", sha, arches)
    count = 0
    for arch, mode, report in zip(arches, modes*2, reports, strict=True):
        count += check_pairs(root / "cases" / f"{arch}-{mode}", arch, mode, report)
    jobs = [(a, m) for a in ("loongarch", "riscv") for m in ("narrow", "wide")]
    slots = sections(root / "slots/run.log", sha, [a for a, _ in jobs])
    cancels = sections(root / "cancel/run.log", sha, [a for a, _ in jobs])
    for (arch, mode), slot, cancel in zip(jobs, slots, cancels, strict=True):
        resume(root / "slots" / f"{arch}-{mode}", arch, mode, slot)
        d = root / "cancel" / f"{arch}-{mode}"
        sector, _, _ = flags(d, mode)
        require(tuple(re.findall(rf"^{arch} (\S+) PASS$", cancel, re.M)) == CASES, d)
        for case in CASES:
            verify_cancel(arch, None, d / case, sector)
        print(arch, mode, len(CASES), "cancellations and alias continuations PASS")
    require(count == 272, count)
    print(sha, count, "paired/shared, 28 slot checks, 24 resumptions, 16 cancellations PASS")


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
