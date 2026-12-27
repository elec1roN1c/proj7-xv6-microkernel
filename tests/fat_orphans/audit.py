"""Check both FATs, reachability, contents and unchanged bytes outside recovery."""
from hashlib import sha256
from pathlib import Path
import re
from struct import unpack_from
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fs_model.layout import fat_allocation
from stream_write.audit import FatImage, fat_file, require

OFFSET = (2000 + 4096) * 1024
LEDGER = 15 * 1024


def variants(seed, parked, nested):
    # Only the marked version can use block 15. An older volume may have
    # unrelated data there, which the mount must leave alone.
    legacy = bytearray(seed)
    for base in (0, 6*512):
        legacy[base+3:base+11] = b"MSDOS5.0"
    legacy[LEDGER:LEDGER+1024] = b"Z"*1024
    yield "legacy", "kept", legacy
    bad = bytearray(parked)
    bad[LEDGER] ^= 1
    yield "mismatch", "reject", bad
    # An advancing cursor must never clear a successor still in a pending chain.
    bad = bytearray(parked)
    head, = unpack_from("<I", parked, LEDGER)
    tail, = unpack_from("<I", parked, 32*512 + 4*head)
    require(2 < tail < 128994, "multi-cluster orphan")
    for base in (LEDGER, LEDGER + 220):
        bad[base+208:base+212] = tail.to_bytes(4, "little")
    yield "clearing-tail", "reject", bad
    keep = int.from_bytes(parked[2080*512 + parked[2080*512:2081*512].index(b"KEEP       ") + 26:][:2], "little")
    next_keep = int.from_bytes(parked[32*512 + 4*keep:32*512 + 4*keep+4], "little") & 0x0fffffff
    for label, field in (("live-head", 0), ("live-tail", 0), ("live-clearing", 52), ("live-loose", 53)):
        bad = bytearray(parked)
        target = keep if label == "live-head" else next_keep
        for base in (LEDGER, LEDGER + 220):
            if field:
                bad[base:base+220] = bytes(220)
            pos = base + 4*field
            bad[pos:pos+4] = target.to_bytes(4, "little")
        yield label, "reject", bad
    bad = bytearray(nested)
    directory = 2080*512 + nested[2080*512:2081*512].index(b"DIR        ")
    first = int.from_bytes(nested[directory+26:directory+28], "little")
    start = (2080 + first - 2)*512
    entry = start + nested[start:start+512].index(b"NEST       ")
    target = int.from_bytes(nested[entry+26:entry+28], "little")
    for base in (LEDGER, LEDGER + 220):
        bad[base:base+4] = target.to_bytes(4, "little")
    yield "live-nested", "reject", bad
    for v, label in ((2, "root"), (128994, "past"), (0, "duplicate")):
        bad = bytearray(parked)
        for pos in (LEDGER, LEDGER + 220):
            bad[pos:pos+4] = v.to_bytes(4, "little") if v else bad[pos+4:pos+8]
        yield label, "reject", bad


def log_ok(arch, log, mode, marker):
    s = log.read_text()
    require(s.startswith(f"qemu-system-{arch}64 ") and " -smp 3 " in s and
            "init: required svcfs ready" in s and "cache=directsync" in s and
            f"$ orphan {mode}\n" in s and s.count(marker) == 1 and
            not any(w in s for w in ("FAIL", "panic:", "kerneltrap")), log)
    return s


def verify(arch, folder, mode, source=None):
    end = "orphan parked\n" if mode == "park" else f"orphan {mode} PASS\n$ "
    log_ok(arch, folder / (mode + ".log"), mode, end)
    fat = FatImage(folder / (mode + ".gz"))
    active = {"KEEP": b"K"*545}
    if mode == "empty":
        active["OLD"] = b""
    if mode in ("seed", "kept"):
        active["OLD"] = b"A"*513
    if mode in ("reuse", "park"):
        active["NEW"] = b"N"*713
    else:
        active["TWO"] = b"T"*7
    for name, data in active.items():
        require(fat_file(fat, name)[1] == data, "wrong data for " + name)
    directory = fat.data[fat.start:fat.start+512]
    for name in ("OLD", "TWO", "NEW", "KEEP"):
        count = sum(directory[i:i+11] == name.encode().ljust(11) for i in range(0, 512, 32))
        require(count == int(name in active), "directory " + name)
    if source is not None:
        require(fat.data[:LEDGER] == source[:LEDGER] and
                fat.data[LEDGER+1024:fat.fat] == source[LEDGER+1024:fat.fat] and
                fat.data[fat.start:] == source[fat.start:], "recovery modified unrelated bytes")
    return fat


def complete(fat, initial):
    fat_allocation(fat)
    require(fat.data[LEDGER:LEDGER+1024] == initial[LEDGER:LEDGER+1024], "ledger not empty")


def replay(arch, out, src, initial):
    recovery = out.name == "recovery"
    mode = "replay" if recovery else ("gap" if out.name == "gap" else "trace")
    text = log_ok(arch, out / "trace.log", mode, f"orphan {mode} PASS\n")
    events = re.findall(r"^orphan disk (\d+) (\d+)$", text, re.M)
    require(events and len(events) == text.count("orphan disk ") == len(list(out.glob("*.blk"))),
            "incomplete stops")
    current = bytearray(src)
    seen = set()
    for i, (seq, block) in enumerate(events, 1):
        offset = int(block) * 1024
        data = (out / f"{i}.blk").read_bytes()
        require(str(i) == seq and len(data) == 1024 and offset < len(current), "block order")
        current[offset:offset+1024] = data
        seen.add(int(block))
        if recovery:
            expected = "reuse"
        else:
            expected = "kept" if b"OLD        " in current[2080*512:2081*512] else "gone"
            if mode == "gap" and expected == "kept":
                expected = "empty"
        cold = verify(arch, out / seq, expected, current)
        complete(cold, initial)
        if expected != "reuse":
            # All operations after deletion target an unnamed file. Its
            # extra clusters must disappear on cold boot as well.
            wanted = bytearray(initial[cold.fat:cold.start])
            if expected == "gone":
                for copy in (0, len(wanted)//2):
                    for clus in ((5,) if mode == "gap" else (5, 6)):
                        wanted[copy+4*clus:copy+4*clus+4] = bytes(4)
            require(cold.data[cold.fat:cold.start] == wanted, "unexpected allocation")
    require(sha256(current).hexdigest() == (out / "end.sha256").read_text().strip(), "last disk")
    require({15, 16, 528} <= seen and (recovery or {1040} <= seen), "missing metadata write")
    print(arch, out.name, len(events), "physical cuts verified")


def audit(arch, out, control):
    seed = verify(arch, out, "seed")
    fat_allocation(seed)
    require(fat_file(seed, "OLD")[2] == [5, 6], "unexpected seed")
    parked = verify(arch, out, "park")
    old = seed.data[seed.start:seed.start+512].index(b"OLD        ")
    new = parked.data[parked.start:parked.start+512].index(b"NEW        ")
    require(old == new, "directory slot not reused")
    cold = verify(arch, out, "reuse", parked.data)
    if control:
        require(parked.data == cold.data, "control changed during mount")
        try:
            fat_allocation(cold)
        except ValueError as e:
            require(str(e) == "FAT32 lost cluster", e)
        else:
            raise ValueError("control did not leak")
        print(arch, "control retains allocated but unreachable clusters")
    else:
        complete(cold, seed.data)
        count = (len(cold.data)-cold.start)//512
        def allocated(fat):
            return sum(bool(v) for v in unpack_from(f"<{count}I", fat.data, fat.fat + 8))
        require(allocated(parked) - allocated(cold) == 5, "lost allocation count")
        print(arch, "recovered five clusters, slot reused, payloads preserved")
        replay(arch, out / "live", seed.data, seed.data)
        short = FatImage(out / "gap/short.gz")
        fat_allocation(short)
        require(fat_file(short, "OLD")[:2] == (5, b""), "gap fixture")
        replay(arch, out / "gap", short.data, short.data)
        replay(arch, out / "recovery", parked.data, seed.data)
        for scenario, mode, data in variants(seed.data, parked.data, FatImage(out / "nested.gz").data):
            folder = out / scenario
            log_ok(arch, folder / (mode + ".log"), mode, f"orphan {mode} PASS\n$ ")
            require(FatImage(folder / (mode + ".gz")).data == data, scenario)
        print(arch, "malformed and live-target records refused, legacy reserved block unchanged")
