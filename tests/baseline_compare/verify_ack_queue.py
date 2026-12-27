"""Rebuild the ACK benchmark tables from the runner, QMP deltas and guest logs."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import lzma
from pathlib import Path
import re
from statistics import median
import struct

from ack_queue import (BASE, START, JOINT, FOLD, PRE_TICKETS, ROOT_BYTES, variants, audit, check_root,
                       queue_stats, require, schedule, ticks)
from check_ack_build import BEFORE
from verify_run import console
from stream_write.audit import root_file

TREES = {
    PRE_TICKETS: "3fb5da21d3c6694f6d0bf45bff9da9b78d7c85fd",
    BASE: "498f055a0df25ac3ea2519a756dc1027fa6b8629",
    START: "9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd",
    JOINT: "babaa1566a110a1e6812b007ac3af9219c2740ed",
    FOLD: "76a99d3e9b903740bc70756d8f41d6e4ca737e4b",
}


def check_build(root, arch, pin, tree, plans):
    meta = json.loads((root / "manifest.json").read_text())
    orig = json.loads((root / "build.json").read_text())
    trees = {**TREES, pin: tree}
    require(meta["arch"] == orig["arch"] == arch and orig["base"] == BASE and
            orig["current"] == orig["previous_pair"] == orig["candidate"] == START and
            meta["candidate"] == pin and meta["cpus"] == orig["cpus"] and
            meta["variants"] == {k: list(v) for k, v in plans.items()} and
            meta["trees"] == {k: trees[v[0]] for k, v in plans.items()}, root)
    if "oldwide" in plans:
        require(meta["frontier"] is True, "expected ticket layout")
    require(meta["latency"] == json.loads((root / "latency.json").read_text()), "latency hashes")
    with lzma.open(root / "seed.img.xz", "rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == orig["hashes"]["image"] == meta["seed"]
                and f.tell() == meta["disk_bytes"], "seed image")
    with lzma.open(root / "seed.img.xz", "rb") as f:
        disk = f.read(ROOT_BYTES)
    require(hashlib.sha256(root_file(disk, "pairbench")[1]).hexdigest() == orig["hashes"]["binary"]
            and disk[1088:1152] == bytes(64), "seed application or receipts")
    blank = b"".join(bytes([i])*1024 for i in range(1, 65))
    for i, name in enumerate(("wb-a", "wb-b"), 16):
        require(root_file(disk, name)[:2] == (i, blank), name)
    require(console(root / "seed.log", arch, "buaa").endswith("$ pairbench seed\nseeded\n$ "), root)
    for name, (_, flags, path) in plans.items():
        for stage in ("speed", "latency", "queue"):
            require(re.fullmatch("[0-9a-f]{64}", meta[stage][name]), name)
            if name == "buaa" and stage == "queue":
                require(meta[stage][name] == meta["latency"][name], name)
                continue
            stem = path if stage == "speed" else f"{name}.{stage}"
            build = (root / (stem + ".build.log")).read_text()
            sources = ["kernel/sysfile.c"]
            if stage != "latency" and name != "buaa":
                sources.extend(["kernel/file.c", "kernel/blkproxy.c", "kernel/fswrite.c"])
                if stage == "speed":
                    sources.extend(["user/svcfs.c", "user/svcblock.c", "kernel/log.c"])
            for source in sources:
                lines = [l for l in build.splitlines() if l.endswith(" " + source) and " -c " in l]
                require(len(lines) == 1 and re.findall(r"-DPROJ7_\w+", lines[0]) == flags.split(),
                        (stem, source))
        if path in orig["hashes"]:
            require(orig["hashes"][path] == meta["speed"][name], name)
        require(meta["speed"][name] != meta["latency"][name] and
                (name == "buaa" or meta["queue"][name] != meta["latency"][name]), name)
    runner = (root / "runner.log").read_text()
    require(f"pin {pin} source {tree}\n" in runner and "filesystem ext2/ext3" in runner, root)
    revision, = re.findall(r"^runner ([a-f0-9]{40})$", runner, re.M)
    scripts = re.findall(r"^([a-f0-9]{64})  (tests/\S+)$", runner, re.M)
    require(len({path for _, path in scripts}) == len(scripts) == 6, "runner scripts")
    return (meta["cpus"], meta["qemu"], revision, scripts), disk, meta.get("frontier", False)


def collect(root, arch, plans, seed, frontier=False):
    output = (root / "runner.log").read_text()
    require(output.endswith("EXIT:0\n"), root)
    timeouts = list(root.glob("*.boot-timeout-*.log"))
    require(Counter(p.name for p in timeouts) == Counter(re.findall(r"^pre-shell timeout: (.+)$", output, re.M)),
            "missing pre-shell records")
    for f in timeouts:
        text = f.read_text()
        require(arch == "loongarch" and "hart " in text and "init:" not in text and "$ " not in text, f)
    entries = defaultdict(list)
    transcripts = []
    names = list(plans)
    lines = (root / "raw.jsonl").read_text().splitlines()
    for key, line in zip(schedule(names), lines, strict=True):
        row = json.loads(line)
        phase, number, clients, name = key
        log = root / f"{phase}-{number}-{clients}-{name}.log"
        require(tuple(row[k] for k in ("phase", "round", "clients", "name")) == key and
                row["log"] == log.name, key)
        folder = plans[name][2]
        text = console(log, arch, folder)
        cold = console(log.with_suffix(".reboot.log"), arch, folder)
        require(f"$ pairbench write 4 {clients}\nREADY\n" in text and text.endswith("!\n verified\n$ ") and
                cold.endswith(f"$ pairbench check 4 {clients}\nchecked\n$ ") and
                text.count("ticks ") == (phase != "speed") and
                text.count("queue ") == (phase == "queue" and name != "buaa"), log)
        transcripts.append(f"{log.name} write 4 {clients} {row['host_ns']//1000} "
                           f"{row['rd_operations']} {row['wr_operations']}")
        row["pairs"] = audit(row, log)
        if "current" not in plans or plans["current"][0] != BEFORE:
            check_root(row, seed, frontier)
        for field in ("receipt", "second"):
            raw = bytes.fromhex(row[field])
            if any(raw):
                key, inode = struct.unpack_from("<II", raw, 12)
                require(1 <= key <= clients and 16 <= inode < 16 + clients, log)
        if phase == "speed":
            row["rate"] = 256e9 / row["host_ns"]
        else:
            row["ticks"] = ticks(log)
            row["p99"] = row["ticks"][253]
            if phase == "queue" and name != "buaa":
                q = queue_stats(log)
                row.update(q)
                row["file_calls"] = q["writes"] + q["status"] + q["confirms"]
        entries[clients, name, phase].append(row)
    require(transcripts == re.findall(r"^\S+\.log write 4 .+$", output, re.M), "runner sequence")
    print(arch, len(lines), "checked batches and reboots,", len(timeouts), "pre-shell retries")
    return entries


def stats(arch, names, data):
    for clients in (1, 2):
        for name in names:
            speed, latency, queue = [data[clients, name, k] for k in ("speed", "latency", "queue")]
            values = sorted(v for r in latency for v in r["ticks"])
            rates = [r["rate"] for r in speed]
            mid = len(rates)//2
            row = dict(arch=arch, clients=clients, name=name, ops=median(rates),
                       first=median(rates[:mid]), repeat=median(rates[mid:]),
                       writes=median(r["wr_operations"] for r in speed),
                       KiB=median(r["wr_bytes"]/1024 for r in speed),
                       min_pairs=min(r["pairs"] for r in speed), pairs=median(r["pairs"] for r in speed),
                       max_pairs=max(r["pairs"] for r in speed), p50=median(values),
                       p95=values[(len(values)*95+99)//100-1], p99=values[(len(values)*99+99)//100-1],
                       batch_p99=median(r["p99"] for r in latency))
            for k in ("joins", "file_calls", "status", "confirms", "ack_ops", "ack_bytes", "clears",
                      "waiting", "holding", "peer_wait", "peer_hold", "confirm_time", "ack_time"):
                norm = 256 if k in ("waiting", "holding", "peer_wait", "peer_hold", "confirm_time", "ack_time") else 1
                row[k] = "" if name == "buaa" else median(r[k] for r in queue) / norm
            # A joining caller waits through its own I/O. Separate it from
            # callers that perform the transaction, including unpaired writes.
            for total, peer in (("waiting", "peer_wait"), ("holding", "peer_hold")):
                owners = [(r[total]-r[peer]) / (256-r["joins"]) for r in queue if name != "buaa"]
                joined = [r[peer] / r["joins"] for r in queue if r.get("joins")]
                row["owner_" + total] = median(owners) if owners else ""
                row["joined_" + total] = median(joined) if joined else ""
            yield row


def comparisons(arch, names, data):
    for clients in (1, 2):
        for name in ("current", "joint", "fold", "compact", "fused", "narrow"):
            if name not in names:
                continue
            for ref in names:
                if name == ref:
                    continue
                row = dict(arch=arch, clients=clients, version=name, reference=ref)
                for phase, metric in [("speed", "rate"), ("latency", "p99"), ("queue", "waiting"),
                                      ("queue", "holding"), ("queue", "confirm_time"), ("queue", "ack_time")]:
                    if phase == "queue" and ref == "buaa":
                        row[metric + "_pct"] = ""
                        continue
                    changes = [100*(a[metric]/b[metric]-1) for a, b in
                               zip(data[clients, name, phase], data[clients, ref, phase], strict=True)]
                    row[metric + "_pct"] = median(changes)
                    if metric == "rate":
                        mid = len(changes)//2
                        row["first_pct"] = median(changes[:mid])
                        row["repeat_pct"] = median(changes[mid:])
                        row["faster"] = sum(x > 0 for x in changes)
                yield row


def write(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()})


def replay(root, out, focus=False, tickets=False):
    pin, tree = (root / "version").read_text().splitlines()
    plans = variants(pin, focus, tickets)
    summaries, deltas = [], []
    machines = []
    for arch in ("loongarch", "riscv"):
        d = root / "bench" / arch
        machine, seed, frontier = check_build(d, arch, pin, tree, plans)
        machines.append(machine)
        data = collect(d, arch, plans, seed, frontier)
        summaries.extend(stats(arch, plans, data))
        deltas.extend(comparisons(arch, plans, data))
    require(machines[0] == machines[1], machines)
    out.mkdir(parents=True, exist_ok=True)
    write(out / "results.csv", summaries)
    write(out / "comparisons.csv", deltas)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--focus", action="store_true")
    mode.add_argument("--tickets", action="store_true")
    args = parser.parse_args()
    replay(args.root, args.out, args.focus, args.tickets)
