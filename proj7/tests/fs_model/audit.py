"""Compare recorded calls and rebooted contents with an independent byte model."""
import argparse
from collections import Counter
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model import Model, NAMES, RESULT, SEEDS, STEPS, STEP, plan
from stream_write.audit import FatImage, fat_file, require, root_file
from layout import fat_allocation, root_allocation

BASE = "41290d31543e3e092c146d0bfd266f3ea16b30ce"


def replay(dev, actions, replies):
    m = Model(dev)
    offset = 0
    for i, (op, a, b, n) in enumerate(STEP.iter_unpack(actions)):
        expected, data = m.apply(i, op.decode(), a, b, n)
        rc, = RESULT.unpack_from(replies, offset)
        where = f"dev={dev} step={i} {op.decode()} {a} {b} {n}"
        require(rc == expected, f"{where}: got {rc}, expected {expected}")
        offset += RESULT.size
        got = replies[offset:offset + len(data)]
        require(got == data, f"{where}: got {got[:8].hex()}, expected {data[:8].hex()}")
        offset += len(data)
        m.count["read_bytes"] += len(data)
        m.count["refusals"] += rc == -1
    require(len(replies) == offset, "extra reply")
    return m


def audit(folder, arch, control):
    seed, cpus = map(int, folder.name.split("-"))
    disk = (folder / "root.img").read_bytes()
    root_allocation(disk)
    steps = root_file(disk, "steps")[1]
    require(steps == plan(seed) and len(steps) == STEPS * STEP.size, f"{folder}: action tape")
    ext = folder / "ext2.img"
    subprocess.run(["e2fsck", "-fn", ext], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
    fat = FatImage(folder / "fat.gz")
    fat_allocation(fat)
    logs = {mode: (folder / (mode+".log")).read_text() for mode in ("live", "cold")}
    for mode, text in logs.items():
        require(f"qemu-system-{arch}64 " in text and f"-smp {cpus} " in text and
                ("init: required svcfs ready" in text) != control and
                not any(s in text for s in ("FAIL", "panic:", "kerneltrap")), folder)
        require("replace " not in text or (not control and mode == "live"), folder)
    events = re.findall(r"^replace (\d+) (\d+) (\d+) (\d+) (\d+)$", logs["live"], re.M)
    targets = [] if control else [(d, i, role) for d in (1, 2, 3)
                                  for i, role in ((256, 4), (512, 3), (768, 4))]
    require(len(events) == len(targets) == logs["live"].count("replace "), f"{folder}: replacement count")
    pids = {}
    for target, event in zip(targets, events):
        d, i, role, old, new = map(int, event)
        require((d, i, role) == target and old == pids.get(role, old) and
                old > 0 and new > 0 and new != old, f"unexpected replacement {event}")
        pids[role] = new
    results = Counter(replacements=len(events))
    for dev in (1, 2, 3):
        replies = {mode: root_file(disk, mode+str(dev))[1] for mode in logs}
        for mode, raw in replies.items():
            require(logs[mode].count(f"fsmodel {mode} {dev} bytes={len(raw)}\n") == 1, folder)
        m = replay(dev, steps, replies["live"])
        results.update(m.count)
        cold = bytearray()
        for i in range(NAMES):
            if i not in m.files:
                cold += RESULT.pack(-1)
                continue
            name = f"q{i}"
            data = m.files[i]
            cold += RESULT.pack(len(data)) + data
            if dev == 1:
                actual = root_file(disk, name)[1]
            elif dev == 2:
                # Truncating through another handle can leave sparse files.
                actual = subprocess.check_output(["debugfs", "-R", f"cat /{name}", ext],
                                                 stderr=subprocess.DEVNULL)
            else:
                actual = fat_file(fat, name)[1]
            require(actual == data, f"dev={dev} {name} raw contents")
        require(replies["cold"] == cold, f"dev={dev} reboot names, sizes or data differ")
    print(arch, seed, cpus, STEPS * 3, "actions verified", results["replacements"], "replacements")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", nargs="+", type=Path)
    parser.add_argument("--full", action="store_true", help="require all 18 cases at one revision")
    args = parser.parse_args()
    if args.full:
        require(sorted(p.name for p in args.arch) == ["loongarch", "riscv"], args.arch)
        require(len({(p / "revision").read_text().strip() for p in args.arch}) == 1, "mixed builds")
    total = Counter()
    for out in args.arch:
        sha = (out / "revision").read_text().strip()
        control = sha == BASE
        folders = sorted(p for p in out.iterdir() if p.is_dir())
        require(folders and re.fullmatch("[0-9a-f]{40}", sha), out)
        if args.full:
            require({p.name for p in folders} == {f"{s}-{n}" for s in SEEDS for n in (1, 3, 8)}, out)
        for folder in folders:
            total.update(audit(folder, out.name, control))
    require(total, "supply a recorded architecture directory")
    print(dict(sorted(total.items())))


if __name__ == "__main__":
    main()
