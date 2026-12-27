"""Reconstruct cold-boot roots and recompute same-round 4 B throughput changes."""
import argparse
import hashlib
from itertools import permutations
import json
import lzma
from pathlib import Path
from statistics import median
import struct

from run import BASE, require
from stream_write.audit import root_file

RC2 = "ad09b3bd802c4788dba0ce0b5ee558b2797b102c"
ROOT_BYTES = 2000 * 1024
NAMES = ("buaa", "team", "candidate")


def check_files(seed, final, clients, name):
    require(len(seed) == len(final) == ROOT_BYTES, "root length")
    nlog, log = struct.unpack_from("<II", seed, 1040)
    allowed = {1, *range(log, log + nlog)}
    ids = []
    for lane, path in enumerate(("wb-a", "wb-b")):
        ino, original, blocks = root_file(seed, path)
        expected = bytearray(original)
        if lane < clients:
            ids.append(ino)
            allowed.add(blocks[0])
            for i in range(256 // clients):
                struct.pack_into("<I", expected, i*4, 0xa5010000 + (lane << 20) + i)
        n, data, actual = root_file(final, path)
        require(n == ino and data == expected and actual == blocks and len(data) == 65536, path)
    require(all(i // 1024 in allowed or seed[i:i+1024] == final[i:i+1024]
                for i in range(0, ROOT_BYTES, 1024)), "unrelated block changed")
    require(seed[1024:1088] == final[1024:1088] and seed[1120:2048] == final[1120:2048],
            "unexpected superblock data or uncleared inline redo")
    if name == "buaa":
        require(final[1088:1120] == bytes(32), "unexpected baseline receipt")
    else:
        magic, state, rid, ino, off, n, result = struct.unpack_from("<IIQIIIi", final, 1088)
        seq = 256 // clients
        require(rid >> 32 and ino in ids and (magic, state, rid & 0xffffffff, off, n, result)
                == (0x31525746, 2, seq, 4*(seq-1), 4, 4), "incorrect ACK")


def replay(folder):
    meta = json.loads((folder / "manifest.json").read_text())
    build = json.loads((folder / "build.json").read_text())
    pin = meta["revisions"]["candidate"]
    arch = meta["arch"]
    require(meta["revisions"] == dict(buaa=BASE, team=RC2, candidate=pin)
            and (build["base"], build["current"], build["candidate"]) == (BASE, RC2, pin)
            and meta["cpus"] == build["cpus"] and arch == build["arch"], folder)
    seed = lzma.decompress((folder / "seed-root.xz").read_bytes())
    rows = [json.loads(line) for line in (folder / "raw.jsonl").read_text().splitlines()]
    console = folder.parent / (arch + ".txt")
    if console.exists():
        logged = [s for s in console.read_text().splitlines() if ".log write " in s]
        require(logged == [f"{r['log']} write 4 {r['clients']} {r['host_ns']//1000} "
                           f"{r['rd_operations']} {r['wr_operations']}" for r in rows], console)
    for stalled in folder.glob("*.boot-timeout-*.log"):
        text = stalled.read_text()
        require(arch == "loongarch" and "hart " in text and "init:" not in text
                and "pairbench" not in text, stalled)
    order = [(rnd, clients, idx, name) for rnd, seq in enumerate(permutations(NAMES), 1)
             for clients in ((2, 1) if rnd % 2 else (1, 2)) for idx, name in enumerate(seq, 1)]
    for row, key in zip(rows, order, strict=True):
        rnd, clients, slot, name = key
        log = folder / f"{rnd}-{clients}-{name}.log"
        require(tuple(row[k] for k in ("round", "clients", "slot", "name")) == key
                and row["log"] == log.name and (row["chunk"], row["calls"], row["mode"]) == (4, 256, "write")
                and row["host_ns"] > 0 and row["wr_operations"] > 0 and row["flush_operations"] == 0, key)
        for path, op, tail in ((log, "write", "READY\n\n!\n verified"),
                               (log.with_suffix(".reboot.log"), "check", "checked")):
            text = path.read_text()
            require(text.startswith(f"qemu-system-{arch}64 ") and f"/{name}/src/kernel/kernel -smp 3 " in text
                    and "cache=directsync" in text and "panic:" not in text and "FAIL" not in text
                    and text.endswith(f"$ pairbench {op} 4 {clients}\n{tail}\n$ "), path)
        final = bytearray(seed)
        for block, data in row["blocks"].items():
            start = 1024 * int(block)
            require(0 <= start < ROOT_BYTES and len(data) == 2048, block)
            final[start:start+1024] = bytes.fromhex(data)
        require(hashlib.sha256(final).hexdigest() == row["reboot_sha256"]
                and final[1088:1120].hex() == row["receipt"], log)
        check_files(seed, final, clients, name)

    print(arch, pin, meta["trees"]["candidate"])
    print("36 batches, 36 cold boots, pre-shell timeouts", len(list(folder.glob("*.boot-timeout-*.log"))))
    for clients in (1, 2):
        print("clients", clients)
        rates = {}
        for name in NAMES:
            group = [r for r in rows if r["clients"] == clients and r["name"] == name]
            rates[name] = [r["calls"]*1e9/r["host_ns"] for r in group]
            writes = median(r["wr_operations"] for r in group)
            kib = median(r["wr_bytes"] for r in group)/1024
            print(f"  {name}: {median(rates[name]):.2f} ops/s, {writes:g} writes, {kib:g} KiB")
        for new, old in (("team", "buaa"), ("candidate", "team"), ("candidate", "buaa")):
            changes = [100*(a/b-1) for a, b in zip(rates[new], rates[old], strict=True)]
            print(f"  {new}/{old}: {median(changes):+.2f}%, faster {sum(v>0 for v in changes)}/6")
    return pin, meta["trees"], meta["cpus"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="extracted archive containing both ISA folders")
    args = parser.parse_args()
    require(replay(args.folder / "loongarch") == replay(args.folder / "riscv"), "mixed versions or CPU sets")
    print("Small write comparison PASS")
