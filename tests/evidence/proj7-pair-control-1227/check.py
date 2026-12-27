#!/usr/bin/env python3
"""Recompute same-tree overwrite comparisons from the archived two-client trials."""
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median
import tarfile

SAMPLES = Path(__file__).with_name("samples.tar.xz")
BASE = "41290d31543e3e092c146d0bfd266f3ea16b30ce"
TEAM = "662491ad9baadaebcb4db7e83a3528fb56170f5c"
TREE = "9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd"
PAIR = "-DPROJ7_DUAL_RECEIPTS -DPROJ7_PAIR_WRITES"
PLANS = {"buaa": [BASE, "", "buaa"], "serial": [TEAM, "", "team"],
         "pair": [TEAM, PAIR, "previous"], "sector": [TEAM, PAIR + " -DPROJ7_SECTOR_ACK", "candidate"]}


def require(ok, label):
    if not ok:
        raise SystemExit(f"FAIL: {label}")


def verify(arch, files):
    meta = json.loads(files["manifest.json"])
    run = files["runner.log"].splitlines()
    require(meta["arch"] == arch and run[-1] == "EXIT:0", arch)
    for name, spec in PLANS.items():
        require(meta["variants"][name] == spec, name)
        if name != "buaa":
            require(meta["trees"][name] == TREE, name)
        builds = files[spec[2] + ".build.log"].splitlines()
        flags = [re.findall(r"-DPROJ7_\w+", s) for s in builds
                 if " -c " in s and s.endswith(" kernel/file.c")]
        require(flags == [spec[1].split()], name + " build")

    trials = {name: {} for name in PLANS}
    for line in files["speed.jsonl"].splitlines():
        row = json.loads(line)
        name, n = row["name"], row["round"]
        stem = f"speed-{n}-2-{name}"
        require(name in PLANS and n not in trials[name] and row["log"] == stem + ".log", stem)
        require((row["phase"], row["clients"], row["mode"], row["chunk"], row["calls"]) ==
                ("speed", 2, "write", 4, 256) and row["host_ns"] > 0, stem)
        timing = f"{row['host_ns']//1000} {row['rd_operations']} {row['wr_operations']}"
        require(f"{stem}.log write 4 2 {timing}" in run, stem + " counters")
        for suffix, verdict in [(".log", "$ pairbench write 4 2\nREADY\n\n!\n verified\n$ "),
                                (".reboot.log", "$ pairbench check 4 2\nchecked\n$ ")]:
            log = files[stem + suffix]
            require(log.startswith(f"qemu-system-{arch}64 ") and "cache=directsync" in log and
                    f"/{PLANS[name][2]}/src/kernel/kernel -smp 3 " in log and
                    log.endswith(verdict), stem + suffix)
        trials[name][n] = row

    timeouts = [f for f in files if "boot-timeout" in f]
    require(timeouts == (["speed-4-2-buaa.boot-timeout-1.log"] if arch == "loongarch" else []), arch)
    for path in timeouts:
        require("pre-shell timeout: " + path in run and "init:" not in files[path], path)
    for name, data in trials.items():
        require(data.keys() == set(range(1, 21)), name + " rounds")
    print(f"{arch}: pre-shell retries {len(timeouts)}, 80 timed batches + 80 reboot checks")
    for name, data in trials.items():
        ops = median(256e9 / r["host_ns"] for r in data.values())
        writes = median(r["wr_operations"] for r in data.values())
        kib = median(r["wr_bytes"] / 1024 for r in data.values())
        print(f"  {name:6} {ops:.1f} ops/s, {writes:g} writes, {kib:g} KiB")
    for new, old in [("serial", "buaa"), ("pair", "serial"), ("sector", "pair"), ("pair", "buaa")]:
        delta = [100 * (trials[old][n]["host_ns"] / trials[new][n]["host_ns"] - 1)
                 for n in range(1, 21)]
        print(f"  {new}/{old}: {median(delta):+.2f}%, faster {sum(v > 0 for v in delta)}/20")


if __name__ == "__main__":
    require(sha256(SAMPLES.read_bytes()).hexdigest() ==
            "d9cebc8c644c83d463692eaa74d6017c5d5638dc8756617a6eab5d235a99acc8", SAMPLES.name)
    with tarfile.open(SAMPLES, "r|xz") as archive:
        raw = {f.name: archive.extractfile(f).read().decode() for f in archive}
    for arch in ("riscv", "loongarch"):
        verify(arch, {k.split("/")[1]: v for k, v in raw.items() if k.startswith(arch + "/")})
    print("Pair control PASS", TREE)
