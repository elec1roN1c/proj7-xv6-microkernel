"""Cut every write of terminal, fragmented and sector-spanning FAT releases."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
from struct import pack_into
import subprocess

from run import OFFSET, ordinary, run, trace
from audit import LEDGER, FatImage, fat_allocation, fat_file, log_ok, require, verify

TABLES = (16*1024, 528*1024)
ROOT = 1040*1024
# Expected groups are explicit. In particular a sector boundary within
# the same 1 KiB block must split 127/128 as well as 255/256.
CASES = {
    "single": [[5]],
    "full": [list(range(128, 256))],
    "split": [[126, 127], [128, 129], [12, 13], [255], [256, 257]],
    "gaps": [[6], [5], [11], [10]],
}


def prepare(seed, groups):
    src = bytearray(seed)
    slot = ROOT + src[ROOT:ROOT+512].index(b"OLD        ")
    chain = sum(groups, [])
    pack_into("<HI", src, slot+26, chain[0], len(chain)*512)
    for table in TABLES:
        src[table+20:table+28] = bytes(8)
        for c, nxt in zip(chain, chain[1:]+[0x0ffffff8]):
            require(not any(src[table+4*c:table+4*c+4]), "fixture collision")
            pack_into("<I", src, table+4*c, nxt)
    dst = src.copy()
    dst[slot] = 0xe5
    for table in TABLES:
        for c in chain:
            pack_into("<I", dst, table+4*c, 0)
    return src, dst


def invalid(seed):
    # KEEP owns clusters 7 and 8. Neither is the start of this range.
    for name, first, extra in (("live-middle", 5, 4), ("sector", 127, 1),
                               ("outside", 128993, 1), ("overflow", 5, 0xffffffff)):
        bad = bytearray(seed)
        for pos in (LEDGER, LEDGER+220):
            pack_into("<II", bad, pos+204, extra, first)
        yield name, bad
    # After a terminal release the primary may be zero only if the
    # secondary has also been cleared. A free head without intent is invalid.
    for name in ("wrong-order", "unmarked"):
        bad, _ = prepare(seed, [[5]])
        slot = ROOT + bad[ROOT:ROOT+512].index(b"OLD        ")
        bad[slot] = 0xe5
        for pos in (LEDGER, LEDGER+220):
            pack_into("<I", bad, pos, 5)
            if name == "wrong-order":
                pack_into("<II", bad, pos+200, 1, slot)
        pack_into("<I", bad, TABLES[0]+20, 0)
        if name == "unmarked":
            pack_into("<I", bad, TABLES[1]+20, 0)
        yield name, bad


def cuts(arch, out, src):
    log = log_ok(arch, out / "trace.log", "drop", "orphan drop PASS\n")
    events = re.findall(r"^orphan disk (\d+) (\d+)$", log, re.M)
    require(len(events) == log.count("orphan disk ") == len(list(out.glob("*.blk"))), out)
    image = src.copy()
    for i, (seq, block) in enumerate(events, 1):
        data = (out / f"{i}.blk").read_bytes()
        require(str(i) == seq and len(data) == 1024, "bad completion")
        start = int(block)*1024
        image[start:start+1024] = data
        yield i, int(block), image
    require(sha256(image).hexdigest() == (out / "end.sha256").read_text().strip(), out)


def exercise(arch, kernel, special, disk, out, fixture):
    seed = fixture[OFFSET:]
    for name, groups in CASES.items():
        src, _ = prepare(seed, groups)
        folder = out / name
        disk.write_bytes(fixture[:OFFSET]+src)
        trace(arch, special, disk, folder, "drop")
        for i, _, image in cuts(arch, folder, src):
            case = folder / str(i)
            case.mkdir()
            disk.write_bytes(fixture[:OFFSET]+image)
            ordinary(arch, kernel, disk, case, "check")
    for name, image in invalid(seed):
        (out / name).mkdir()
        disk.write_bytes(fixture[:OFFSET]+image)
        ordinary(arch, kernel, disk, out / name, "reject")
    disk.write_bytes(fixture)
    ordinary(arch, kernel, disk, out, "swap")
    ordinary(arch, kernel, disk, out, "swapped")


def audit(arch, out):
    seed = verify(arch, out, "seed")
    require(fat_file(seed, "KEEP")[2] == [7, 8], "unexpected neighbor")
    for name, groups in CASES.items():
        folder = out / name
        src, dst = prepare(seed.data, groups)
        expected = [15, 1040]
        for group in groups:
            if len(groups) > 1:
                expected.append(15)
            expected.extend([528 + group[0]//256, 16 + group[0]//256])
        expected.append(15)
        seen = []
        for i, block, image in cuts(arch, folder, src):
            seen.append(block)
            case = folder / str(i)
            log_ok(arch, case / "check.log", "check", "orphan check PASS\n$ ")
            cold = FatImage(case / "check.gz")
            fat_allocation(cold)
            require(cold.data == (src if i == 1 else dst), (arch, name, i, "cold disk"))
        require(seen == expected and image == dst, (arch, name, seen, expected))
        print(arch, name, len(sum(groups, [])), "clusters", len(seen), "physical cuts PASS")
    for name, image in invalid(seed.data):
        log_ok(arch, out / name / "reject.log", "reject", "orphan reject PASS\n$ ")
        require(FatImage(out / name / "reject.gz").data == image, name)
    log_ok(arch, out / "swap.log", "swap", "orphan parked\n")
    log_ok(arch, out / "swapped.log", "swapped", "orphan swapped PASS\n$ ")
    prior, cold = FatImage(out / "swap.gz"), FatImage(out / "swapped.gz")
    slot = ROOT + seed.data[ROOT:ROOT+512].index(b"OLD        ")
    require(prior.data[slot:slot+11] == b"NEW        " and cold.data[ROOT:] == prior.data[ROOT:],
            "replacement entry")
    fat_allocation(cold)
    require(not any(cold.data[LEDGER:LEDGER+1024]) and
            fat_file(cold, "NEW")[1] == b"N"*7, "replacement recovery")
    print(arch, "six invalid records refused without writes and immediate slot reuse PASS")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--build")
    args = ap.parse_args()
    pin = None
    if args.build:
        pin = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                       args.build + "^{commit}"], text=True).strip()
    for arch in ("riscv", "loongarch"):
        out = args.folder / arch
        if args.build:
            run(arch, pin, out, False, exercise)
        revision = (out / "revision").read_text().strip()
        require(re.fullmatch("[0-9a-f]{40}", revision) and revision == (pin or revision), out)
        pin = revision
        audit(arch, out)
