"""Same revision, image and BUAA bigfile. Suppress only FAT32 cursor reuse in the control."""
import argparse
import io
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from baseline_compare.run import Guest, counters, digest, request, require


def build(arch, revision, work, out):
    data = subprocess.check_output(["git", "archive", revision, "src"])
    with tarfile.open(fileobj=io.BytesIO(data)) as files:
        files.extractall(work, filter="data")
    src = work / "src"
    kernels = {}
    for name in ["cursor", "control"]:
        if name == "control":
            block = src / "kernel/block.c"
            text = block.read_text()
            require(text.count("return fs_volume_epoch(dev);") == 1, "control patch")
            block.write_text(text.replace("return fs_volume_epoch(dev);", "return 0;"))
        with (out / f"{name}.build").open("wb") as log:
            cmd = ["make", "-j4", f"ARCH={arch}", "kernel/kernel"]
            if name == "cursor":
                cmd.append("fs.img")
            subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        kernels[name] = work / name
        shutil.copyfile(src / "kernel/kernel", kernels[name])
    require(digest(kernels["control"]) != digest(kernels["cursor"]), "same kernels")
    return kernels, src / "fs.img"


def exercise(arch, kernel, disk, log, seed=False):
    sock = disk.with_suffix(".sock")
    sock.unlink(missing_ok=True)
    with Guest(arch, kernel, disk, log, qmp=sock) as g:
        g.wait_for(b"\n$ ")
        if seed:
            g.shell("mkdir /fat")
        require(b"mount: fat32 on /fat dev 3\n" in g.shell("mount fat32 /fat"), log)
        rows = []
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), log)
                request(stream, "qmp_capabilities")
                for mode in (["keep"] if seed else ["verify", "keep"]):
                    before = counters(stream)
                    start = time.monotonic_ns()
                    trace = g.shell("bigfile /fat/data " + mode)
                    elapsed = time.monotonic_ns() - start
                    after = counters(stream)
                    require(f"bigfile: ok (1048576 bytes, {mode})\n$ ".encode() in trace, log)
                    rows.append(dict(mode=mode, ns=elapsed, before=before, after=after))
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=["riscv", "loongarch"])
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        kernels, seed = build(args.arch, sha, work, out)
        exercise(args.arch, kernels["cursor"], seed, out / "seed.log", True)
        meta = dict(arch=args.arch, revision=sha, seed=digest(seed),
                    kernels={k: digest(v) for k, v in kernels.items()})
        (out / "source.json").write_text(json.dumps(meta, indent=2) + "\n")
        disk = work / "trial.img"
        with (out / "runs.jsonl").open("w") as f:
            for i in range(6):
                for name in list(kernels)[::1 if i % 2 else -1]:
                    shutil.copyfile(seed, disk)
                    require(digest(disk) == meta["seed"], disk)
                    rows = exercise(args.arch, kernels[name], disk, out / f"{i}-{name}.log")
                    print(json.dumps(dict(index=i, name=name, rows=rows)), file=f, flush=True)
                    print(args.arch, i, name, [r["ns"] for r in rows], flush=True)


if __name__ == "__main__":
    main()
