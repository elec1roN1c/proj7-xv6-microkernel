"""Compare the BUAA, RC2 and candidate kernels on a shared, fresh BUAA fixture."""
import argparse
import hashlib
from itertools import permutations
import json
import lzma
import os
from pathlib import Path
import socket
import subprocess
import tempfile

from run import BASE, HERE, boot, build, digest, measure, request, require, verify
from journal.run import copy_disk
from rc3_replay import RC2, ROOT_BYTES, check_files


def ref(name):
    return subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                    name], cwd=HERE, text=True).strip()


def trial(arch, work, name, kernel, image, sha, seed, clients, log):
    # Keep an independent snapshot before run.verify performs its cold boot.
    disk = work / "trial.img"
    copy_disk(image, disk)
    require(digest(disk) == sha, "fixture mismatch")
    sock = work / "qmp"
    sock.unlink(missing_ok=True)
    case = ("write", 4, clients)
    with boot(arch, kernel, disk, log, True, sha, qmp=sock) as g:
        require((b"init: required svcfs ready" in g.output) == (name != "buaa"), log)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), log)
                request(stream, "qmp_capabilities")
                row = measure(g, stream, case)
    with disk.open("rb") as source:
        cut = source.read(ROOT_BYTES)
    row["receipt"] = verify(arch, name, kernel, disk, log, case, row["calls"], True)
    with disk.open("rb") as source:
        require(cut == source.read(ROOT_BYTES), (log, "root changed on reboot"))
    check_files(seed, cut, clients, name)
    row["blocks"] = {str(i // 1024): cut[i:i+1024].hex() for i in range(0, ROOT_BYTES, 1024)
                     if cut[i:i+1024] != seed[i:i+1024]}
    row["reboot_sha256"] = hashlib.sha256(cut).hexdigest()
    return row


def main(arch, candidate, out):
    require(not os.environ.get("CPPFLAGS"), "use default kernels")
    out.mkdir(parents=True)
    pins = {"buaa": BASE, "team": RC2, "candidate": ref(candidate + "^{commit}")}
    versions = dict(arch=arch, revisions=pins, cpus=sorted(os.sched_getaffinity(0)),
                    trees={n: ref(v + ":src") for n, v in pins.items()},
                    qemu=subprocess.check_output(["qemu-system-" + arch + "64", "--version"],
                                                 text=True).splitlines()[0])
    (out / "manifest.json").write_text(json.dumps(versions, indent=2) + "\n")
    with tempfile.TemporaryDirectory() as tmp, (out / "raw.jsonl").open("w") as raw:
        work = Path(tmp)
        kernels, image, sha = build(arch, work, out, pins["candidate"], team=RC2)
        with image.open("rb") as source:
            seed = source.read(ROOT_BYTES)
        (out / "seed-root.xz").write_bytes(lzma.compress(seed, preset=1))
        for number, order in enumerate(permutations(kernels), 1):
            for clients in ((2, 1) if number % 2 else (1, 2)):
                for slot, name in enumerate(order, 1):
                    log = out / f"{number}-{clients}-{name}.log"
                    row = trial(arch, work, name, kernels[name], image, sha, seed, clients, log)
                    row.update(round=number, slot=slot, name=name, log=log.name)
                    print(json.dumps(row), file=raw, flush=True)
            print(arch, "round", number, "PASS", flush=True)
        require(digest(image) == sha, "changed seed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=["loongarch", "riscv"])
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    main(args.arch, args.candidate, args.out.resolve())
