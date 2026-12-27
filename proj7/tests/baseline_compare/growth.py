"""Balanced cold-image file creation, 128 KiB growth, close and reboot."""
import argparse
import hashlib
from itertools import permutations
import json
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time

from run import BEFORE_CACHE, BEFORE_MEMORY, BEFORE_SLOTS, LOOKUP, boot, build, counters, digest, request, require
from service.fat_snapshot import FatImage, snapshot_fat
from stream_write.audit import root_file, ext_file, fat_file
from stream_write.run import mount

BEFORE_REDO = "7e21bcc350e0f1fb7ae768e053a85c11ac1464ab"
BEFORE_APPEND = "b1e33efeaa9e12ab54efee3543febc44a712da4c"
CASES = [(d, n) for d in (1, 2, 3) for n in (512, 4096)]
SIZE = 128 * 1024


def measure(g, stream, dev, rnd, chunk):
    args = f"{dev} {rnd} {chunk}"
    pos = len(g.output)
    g.proc.stdin.write(f"growth run {args}\n".encode())
    g.proc.stdin.flush()
    g.wait_for(b"READY\n", pos)
    row = dict(dev=dev, chunk=chunk, before=counters(stream))
    for marker, phase in ((b"+", "create"), (b"!", "write_close")):
        pos = len(g.output)
        start = time.monotonic_ns()
        g.proc.stdin.write(b"\n")
        g.proc.stdin.flush()
        g.wait_for(marker, pos)
        row[phase + "_ns"] = time.monotonic_ns() - start
        row[phase] = counters(stream)
    pos = len(g.output)
    g.proc.stdin.write(b"\n")
    g.proc.stdin.flush()
    g.wait_for(b"\n$ ", pos)
    require(f"growth run {args} PASS\n$ ".encode() in g.output[pos:] and
            b"FAIL" not in g.output, g.serial)
    return row


def save(disk, folder):
    with disk.open("rb") as f:
        (folder / "root.img").write_bytes(f.read(2000 * 1024))
        (folder / "ext2.img").write_bytes(f.read(4096 * 1024))
    snapshot_fat(disk, folder / "fat.gz")


def inspect(folder, rnd):
    root = (folder / "root.img").read_bytes()
    ext = folder / "ext2.img"
    fat = FatImage(folder / "fat.gz")
    h = hashlib.sha256(root)
    h.update(ext.read_bytes())
    h.update(fat.data)
    require(h.hexdigest() == (folder / "disk.sha256").read_text().strip(), folder)
    subprocess.run(["e2fsck", "-fn", ext], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
    for dev, chunk in CASES:
        name = f"g{chunk}"
        reader = (root_file, ext_file, fat_file)[dev-1]
        _, data, _ = reader((root, ext, fat)[dev-1], name)
        tag = 0xa0000000 | dev << 24 | rnd << 20 | (chunk == 4096) << 16
        want = b"".join((tag | i).to_bytes(4, "little") for i in range(SIZE // 4))
        require(data == want, (folder, dev, chunk))


def trial(arch, kernel, image, sha, work, folder, name, rnd, order):
    folder.mkdir()
    disk = work / "trial.img"
    shutil.copyfile(image, disk)
    require(digest(disk) == sha, "damaged fixture")
    sock = work / "qmp"
    sock.unlink(missing_ok=True)
    log = folder / "live.log"
    with boot(arch, kernel, disk, log, True, sha, qmp=sock) as g:
        require((b"init: required svcfs ready" in g.output) == (name != "buaa"), log)
        mount(g, False)
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), log)
                request(stream, "qmp_capabilities")
                rows = [measure(g, stream, dev, rnd, chunk) for dev, chunk in order]
    (folder / "counters.json").write_text(json.dumps(rows, indent=2) + "\n")
    after = digest(disk)
    (folder / "disk.sha256").write_text(after + "\n")
    save(disk, folder)
    inspect(folder, rnd)
    with boot(arch, kernel, disk, folder / "reboot.log", True, after) as g:
        mount(g, False)
        for dev, chunk in order:
            args = f"{dev} {rnd} {chunk}"
            require(f"growth check {args} PASS\n$ ".encode() in g.shell(f"growth check {args}"), g.serial)
    require(digest(disk) == after, "read-only check changed disk")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=("riscv", "loongarch"))
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    controls = ap.add_mutually_exclusive_group()
    controls.add_argument("--before-redo", dest="control", action="store_const", const=BEFORE_REDO,
                          help="use 7e21bcc as the middle control")
    controls.add_argument("--before-append", dest="control", action="store_const", const=BEFORE_APPEND,
                          help="use b1e33ef as the middle control")
    controls.add_argument("--before-cache", dest="control", action="store_const", const=BEFORE_CACHE,
                          help="use 4cd1984 as the middle control")
    controls.add_argument("--before-slots", dest="control", action="store_const", const=BEFORE_SLOTS,
                          help="use 2f35705 as the middle control")
    controls.add_argument("--before-memory", dest="control", action="store_const", const=BEFORE_MEMORY,
                          help="use 641c633 as the middle control")
    args = ap.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    out = args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        control = args.control or LOOKUP
        kernels, image, disk_sha = build(args.arch, work, out, sha, control, growth=True)
        for rnd, variants in enumerate(permutations(kernels), 1):
            order = CASES[rnd-1:] + CASES[:rnd-1]
            for name in variants:
                trial(args.arch, kernels[name], image, disk_sha, work, out / f"{rnd}-{name}",
                      name, rnd, order)
                print(args.arch, rnd, name, "6 files PASS", flush=True)


if __name__ == "__main__":
    main()
