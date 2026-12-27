"""Cut every write of terminal, fragmented and sector-spanning FAT releases."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
from struct import pack_into, unpack_from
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
    for i, c in enumerate(chain):
        pos = ROOT + (c-2)*512
        src[pos:pos+512] = bytes([i+1])*512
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


def records(seed):
    # Remove OLD first. Both ends of 6..10 are free. Only the interior
    # conflicts with KEEP and TWO. Checking just the first cluster fails.
    _, free = prepare(seed, [[5]])
    for name, first, extra in (("clear-ok", 5, 1), ("live-middle", 6, 4), ("sector", 127, 1),
                               ("outside", 128993, 1), ("overflow", 5, 0xffffffff)):
        bad = free.copy()
        for pos in (LEDGER, LEDGER+220):
            pack_into("<II", bad, pos+204, extra, first)
        yield name, bad, free if name == "clear-ok" else None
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
        yield name, bad, None


def cuts(arch, out, src, swap=False):
    mode = "swap" if swap else "drop"
    log = log_ok(arch, out / "trace.log", mode, "$ orphan swap\n" if swap else "orphan drop PASS\n")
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


def expected_writes(src, groups):
    slot = ROOT + src[ROOT:ROOT+512].index(b"OLD        ")
    model = src.copy()
    for pos in (LEDGER, LEDGER+220):
        pack_into("<I", model, pos, groups[0][0])
        pack_into("<II", model, pos+200, 1, slot)
    yield 15, model
    model[slot] = 0xe5
    yield 1040, model
    for j, group in enumerate(groups):
        if len(groups) > 1:
            successor = groups[j+1][0] if j+1 < len(groups) else 0
            for pos in (LEDGER, LEDGER+220):
                pack_into("<I", model, pos, successor)
                pack_into("<III", model, pos+200, 0, len(group)-1, group[0])
            yield 15, model
        for table in reversed(TABLES):
            for c in group:
                pack_into("<I", model, table+4*c, 0)
            yield table//1024 + group[0]//256, model
    model[LEDGER:LEDGER+440] = bytes(440)
    yield 15, model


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
    for name, image, clean in records(seed):
        (out / name).mkdir()
        disk.write_bytes(fixture[:OFFSET]+image)
        ordinary(arch, kernel, disk, out / name, "check" if clean else "reject")
    disk.write_bytes(fixture)
    trace(arch, special, disk, out / "swap", "swap")
    ordinary(arch, kernel, disk, out, "swapped")


def audit(arch, out):
    seed = verify(arch, out, "seed")
    require(fat_file(seed, "KEEP")[2] == [7, 8], "unexpected neighbor")
    for name, groups in CASES.items():
        folder = out / name
        src, dst = prepare(seed.data, groups)
        for event, expected in zip(cuts(arch, folder, src), expected_writes(src, groups), strict=True):
            i, block, image = event
            require(block == expected[0] and image == expected[1], (arch, name, i, "running disk"))
            case = folder / str(i)
            log_ok(arch, case / "check.log", "check", "orphan check PASS\n$ ")
            cold = FatImage(case / "check.gz")
            fat_allocation(cold)
            require(cold.data == (src if i == 1 else dst), (arch, name, i, "cold disk"))
        require(image == dst, (arch, name, "last disk"))
        print(arch, name, len(sum(groups, [])), "clusters", i, "physical cuts PASS")
    for name, image, clean in records(seed.data):
        mode = "check" if clean else "reject"
        log_ok(arch, out / name / f"{mode}.log", mode, f"orphan {mode} PASS\n$ ")
        require(FatImage(out / name / f"{mode}.gz").data == (clean or image), name)
    log_ok(arch, out / "swapped.log", "swapped", "orphan swapped PASS\n$ ")
    cold = FatImage(out / "swapped.gz")
    slot = ROOT + seed.data[ROOT:ROOT+512].index(b"OLD        ")
    for _, block, prior in cuts(arch, out / "swap", bytearray(seed.data), True):
        if prior[slot:slot+11] == b"NEW        ":
            require(block == 1040 and prior[LEDGER:LEDGER+220] == prior[LEDGER+220:LEDGER+440]
                    and unpack_from("<I", prior, LEDGER) == (5,)
                    and not any(prior[LEDGER+4:LEDGER+220]), "slot reused before confirmation")
    require(prior[slot:slot+11] == b"NEW        " and cold.data[ROOT:] == prior[ROOT:], "replacement")
    fat_allocation(cold)
    require(not any(cold.data[LEDGER:LEDGER+1024]) and
            fat_file(cold, "NEW")[1] == b"", "replacement recovery")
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
