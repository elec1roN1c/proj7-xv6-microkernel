"""Measure explicit recovery versus automatic write on identical production kernels and disks."""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import shutil
from statistics import median
import struct
import subprocess
import tempfile

from ack_queue import (HERE, ROOT_BYTES, SECTOR, TOGETHER, audit, check_root, copy_disk, digest,
                       gitref, require, sample, schedule, stopped)
from run import boot
from release.footprint import loads, load_digest
from stream_write.audit import root_file
from verify_ack_queue import write
from verify_run import console

FLAGS = {"fused": TOGETHER, "narrow": TOGETHER + SECTOR}
BLANK = b"".join(bytes([i])*1024 for i in range(1, 65))


def order():
    variants = [(width, mode) for width in FLAGS for mode in ("write", "ticket")]
    for phase, number, clients, (width, mode) in schedule(variants):
        if phase == "speed":
            yield number, clients, width, mode


def build(arch, pin, out, work):
    kernels = {}
    for name, flags in FLAGS.items():
        tree = work / name
        tree.mkdir()
        raw = subprocess.check_output(["git", "archive", pin, "src"], cwd=HERE.parents[1])
        subprocess.run(["tar", "-xf", "-"], cwd=tree, input=raw, check=True)
        src = tree / "src"
        cmd = ["make", "-j4", "ARCH=" + arch, "CPPFLAGS=" + flags, "kernel/kernel"]
        if not kernels:
            shutil.copyfile(HERE / "pairbench.c", src / "user/pairbench.c")
            for file in ("wb-a", "wb-b"):
                (src / file).write_bytes(BLANK)
            cmd += ["fs.img", "UPROGS=user/_init user/_sh user/_pairbench user/_receipt user/_cat user/_echo wb-a wb-b"]
            image = src / "fs.img"
        with (out / (name + ".build.log")).open("wb") as log:
            subprocess.run(cmd, cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
        kernels[name] = src / "kernel/kernel"
    # Let init create /console once, before any of the timed boots.
    with boot(arch, kernels["fused"], image, out / "seed.log", True) as g:
        require(g.shell("receipt list wb-a") == b"receipt list wb-a\nno receipts\n$ ", "seed")
    with image.open("rb") as f, lzma.open(out / "seed.img.xz", "wb", preset=2) as target:
        shutil.copyfileobj(f, target)
    meta = dict(arch=arch, pin=pin, tree=gitref(pin + ":src"), cpus=sorted(os.sched_getaffinity(0)),
                qemu=subprocess.check_output(["qemu-system-" + arch + "64", "--version"], text=True).splitlines()[0],
                binary=digest(image.parent / "user/_pairbench"), seed=digest(image),
                loaded={k: load_digest(loads(v.read_bytes())) for k, v in kernels.items()},
                kernels={k: digest(v) for k, v in kernels.items()})
    (out / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    return kernels, image, meta["seed"]


def validate(row, root, log):
    if row["mode"] == "write":
        audit(row, log)
        check_root(row, root, True)
        return
    clients, n = row["clients"], row["calls"]
    ack = 512 if row["name"] == "narrow" else 1024
    require((row["chunk"], n, row["flush_operations"]) == (4, 256, 0) and row["host_ns"] > 0 and
            (row["wr_operations"], row["wr_bytes"]) == (10*n, (4096 + 6144 + ack)*n), log)
    ids, labels = set(), []
    for field in ("receipt", "second"):
        raw = bytes.fromhex(row[field])
        if field == "second" and raw == bytes(32):
            labels.append(0)
            continue
        magic, state, rid, ino, off, count, result = struct.unpack("<IIQIIIi", raw)
        require((magic, state, count, result) == (0x31525746, 2, 4, 4) and 16 <= ino < 16+clients and
                off % 4 == 0 and off < 1024//clients and (rid & 0xffffffff) == 1 and
                1 <= rid >> 32 <= n and rid not in ids, log)
        ids.add(rid)
        labels.append(1 + (ino-16)*256 + off//4)
    require((n << 32) + 1 in ids and len(ids) <= clients, log)
    check_root(row, root, True, labels)


def run(arch, pin, out):
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "raw.jsonl").open("w") as f:
        work = Path(tmp)
        kernels, disk, sha = build(arch, pin, out, work)
        with disk.open("rb") as image:
            seed = image.read(ROOT_BYTES)
        for number, clients, name, mode in order():
            log = out / f"{number}-{clients}-{name}-{mode}.log"
            row, = sample(arch, "team", kernels[name], disk, sha, work, log, [(mode, 4, clients)],
                          retry_harts=True, copy_fixture=copy_disk, capture_bytes=ROOT_BYTES)
            stopped(row, work, seed, log)
            row.update(phase="speed", round=number, name=name, log=log.name)
            print(json.dumps(row), file=f, flush=True)
            validate(row, seed, log)
        require(digest(disk) == sha, "fixture changed")


def replay(base, checks, target):
    pin, tree = (base / "version").read_text().splitlines()
    require((base / "version").read_bytes() == (checks / "version").read_bytes(), "different builds")
    results = []
    for arch in ("loongarch", "riscv"):
        folder = base / "cost" / arch
        runner = (folder / "runner.log").read_text()
        meta = json.loads((folder / "manifest.json").read_text())
        bench = base / "bench" / arch
        control = json.loads((bench / "manifest.json").read_text())
        require((meta["arch"], meta["pin"], meta["tree"]) == (arch, pin, tree) and
                meta["cpus"] == control["cpus"] and meta["qemu"] == control["qemu"] and
                "filesystem ext2/ext3" in runner and f"pin {pin} source {tree}\n" in runner and
                runner.endswith("EXIT:0\n"), folder)
        for width, flags in FLAGS.items():
            build_log = (folder / (width + ".build.log")).read_text().splitlines()
            for source in ("kernel/sysfile.c", "kernel/fswrite.c", "user/svcfs.c", "user/svcblock.c"):
                line, = [x for x in build_log if " -c " in x and x.endswith(" " + source)]
                require(re.findall(r"-DPROJ7_\w+", line) == flags.split(), line)
            for tag, name in (("current", width), ("before", "oldwide" if width == "fused" else "oldnarrow")):
                case = f"{arch}-{'wide' if width == 'fused' else 'narrow'}-{tag}"
                expected = (checks / "tickets" / case / "load.sha256").read_text().strip()
                require(control["loaded"][name] == expected and re.fullmatch("[0-9a-f]{64}", expected), case)
                if tag == "current":
                    require(meta["loaded"][width] == expected, case)
        with lzma.open(folder / "seed.img.xz", "rb") as f:
            require(hashlib.file_digest(f, "sha256").hexdigest() == meta["seed"], folder)
            f.seek(0)
            seed = f.read(ROOT_BYTES)
        require(hashlib.sha256(root_file(seed, "pairbench")[1]).hexdigest() == meta["binary"] and
                seed[1088:1168] == bytes(80) and
                all(root_file(seed, file)[:2] == (16+i, BLANK) for i, file in enumerate(("wb-a", "wb-b"))),
                "non-pristine seed")
        retries = sorted(folder.glob("*.boot-timeout-*.log"))
        require(sorted(re.findall(r"^pre-shell timeout: (.+)$", runner, re.M)) == [x.name for x in retries], arch)
        for path in retries:
            text = path.read_text()
            require(arch == "loongarch" and "hart " in text and "init:" not in text and "$ " not in text, path)
        data, trace = {}, []
        for key, raw in zip(order(), (folder / "raw.jsonl").read_text().splitlines(), strict=True):
            number, clients, width, mode = key
            row = json.loads(raw)
            log = folder / f"{number}-{clients}-{width}-{mode}.log"
            require(tuple(row[k] for k in ("round", "clients", "name", "mode")) == key and
                    row["log"] == log.name and row["phase"] == "speed", key)
            live = console(log, arch, width)
            cold = console(log.with_suffix(".reboot.log"), arch, width)
            require(live.endswith(f"$ pairbench {mode} 4 {clients}\nREADY\n\n!\n verified\n$ ") and
                    cold.endswith(f"$ pairbench check 4 {clients}\nchecked\n$ "), log)
            trace.append(f"{log.name} {mode} 4 {clients} {row['host_ns']//1000} "
                         f"{row['rd_operations']} {row['wr_operations']}")
            validate(row, seed, log)
            data.setdefault((clients, width, mode), []).append(row)
        require(trace == re.findall(r"^\S+\.log (?:write|ticket) 4 .+$", runner, re.M), "runner sequence")
        for clients in (1, 2):
            for width in FLAGS:
                auto, tracked = [data[clients, width, kind] for kind in ("write", "ticket")]
                results.append(dict(arch=arch, clients=clients, width=width, rounds=len(auto),
                                    automatic=median(256e9/r["host_ns"] for r in auto),
                                    tracked=median(256e9/r["host_ns"] for r in tracked),
                                    paired_pct=median(100*(a["host_ns"]/b["host_ns"]-1)
                                                      for a, b in zip(auto, tracked, strict=True)),
                                    automatic_writes=median(r["wr_operations"] for r in auto),
                                    tracked_writes=median(r["wr_operations"] for r in tracked),
                                    automatic_KiB=median(r["wr_bytes"] for r in auto)/1024,
                                    tracked_KiB=median(r["wr_bytes"] for r in tracked)/1024))
        print(arch, len(trace), "checked cost batches and reboots,", len(retries), "pre-shell retries")
    write(target, results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True, dest="action")
    measure = actions.add_parser("run")
    measure.add_argument("arch", choices=("riscv", "loongarch"))
    measure.add_argument("rev")
    measure.add_argument("out", type=Path)
    verify = actions.add_parser("replay")
    verify.add_argument("performance", type=Path)
    verify.add_argument("checks", type=Path)
    verify.add_argument("csv", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        run(args.arch, gitref(args.rev + "^{commit}"), args.out.resolve())
    else:
        replay(args.performance, args.checks, args.csv)
