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
    mode = "replay" if recovery else "trace"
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
        cold = verify(arch, out / seq, expected, current)
        complete(cold, initial)
        if expected != "reuse":
            # All operations after deletion target an unnamed file. Its
            # extra clusters must disappear on cold boot as well.
            wanted = bytearray(initial[cold.fat:cold.start])
            if expected == "gone":
                for copy in (0, len(wanted)//2):
                    for clus in (5, 6):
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
        replay(arch, out / "recovery", parked.data, seed.data)
