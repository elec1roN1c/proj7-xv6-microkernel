"""Audit the interrupted LoongArch series separately and retry its exact seed."""
import argparse
import hashlib
import json
import lzma
from pathlib import Path
import shutil
from statistics import median
import tempfile

from ack_queue import ROOT_BYTES, copy_disk, digest, require, sample, stopped
from ticket_cost import build, order, validate
from verify_run import console


def check(row, path, seed):
    n = row["clients"]
    mode = row["mode"]
    trace = console(path, "loongarch", row["name"])
    cold = console(path.with_suffix(".reboot.log"), "loongarch", row["name"])
    require(trace.endswith(f"$ pairbench {mode} 4 {n}\nREADY\n\n!\n verified\n$ ") and
            cold.endswith(f"$ pairbench check 4 {n}\nchecked\n$ "), path)
    validate(row, seed, path)


def diagnose(root, out, rerun):
    folder = root / "loongarch"
    pin, tree = (root / "version").read_text().splitlines()
    meta = json.loads((folder / "manifest.json").read_text())
    require((meta["pin"], meta["tree"]) == (pin, tree), folder)
    with lzma.open(folder / "seed.img.xz") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == meta["seed"], folder)
        f.seek(0)
        seed = f.read(ROOT_BYTES)
    plan = list(order())
    rows = list(map(json.loads, (folder / "raw.jsonl").read_text().splitlines()))
    require(len(rows) == 150 and plan[len(rows)] == (19, 1, "narrow", "ticket"), folder)
    rates = {}
    for row, key in zip(rows, plan[:150], strict=True):
        i, clients, width, mode = key
        require((row["round"], row["clients"], row["name"], row["mode"]) == key and
                row["log"] == f"{i}-{clients}-{width}-{mode}.log", key)
        check(row, folder / row["log"], seed)
        rates[key] = 256e9 / row["host_ns"]
    fail = folder / "19-1-narrow-ticket.log"
    log = (folder / "runner.log").read_text()
    require(fail.read_text().endswith("$ pairbench ticket 4 1\nREADY\n\n") and
            "timed out waiting for b'!'" in log and log.endswith(fail.name + "\nEXIT:1\n"), fail)
    for n in (1, 2):
        for w in ("fused", "narrow"):
            changes = [100*(rates[i, n, w, "ticket"]/rates[i, n, w, "write"]-1) for i in range(1, 20)
                       if (i, n, w, "ticket") in rates and (i, n, w, "write") in rates]
            print("interrupted", n, w, len(changes), "complete pairs", round(median(changes), 2), "%")

    if rerun:
        # Rebuild the kernel, but exercise the original interrupted disk image.
        out.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as tmp, (out / "raw.jsonl").open("w") as f:
            work = Path(tmp)
            kernels, _, _ = build("loongarch", pin, out, work)
            disk = work / "original.img"
            with lzma.open(folder / "seed.img.xz") as a, disk.open("wb") as b:
                shutil.copyfileobj(a, b)
            for i in range(8):
                path = out / f"retry-{i}.log"
                row, = sample("loongarch", "team", kernels["narrow"], disk, meta["seed"], work,
                              path, [("ticket", 4, 1)], copy_fixture=copy_disk, capture_bytes=ROOT_BYTES)
                stopped(row, work, seed, path)
                row.update(name="narrow", log=path.name)
                print(json.dumps(row), file=f, flush=True)
                check(row, path, seed)
            require(digest(disk) == meta["seed"], disk)
    retry = json.loads((out / "manifest.json").read_text())
    for k in ("pin", "tree", "loaded", "cpus", "qemu"):
        require(meta[k] == retry[k], k)
    results = list(map(json.loads, (out / "raw.jsonl").read_text().splitlines()))
    require(len(results) == 8, out)
    for i, row in enumerate(results):
        path = out / f"retry-{i}.log"
        require((row["log"], row["mode"], row["name"], row["clients"]) ==
                (path.name, "ticket", "narrow", 1), path)
        check(row, path, seed)
        print("diagnostic", i, row["wr_operations"], row["host_ns"], row["wr_total_time_ns"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rerun", action="store_true")
    args = parser.parse_args()
    diagnose(args.root.resolve(), args.out.resolve(), args.rerun)
