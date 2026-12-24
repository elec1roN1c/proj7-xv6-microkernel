"""Lose a block completion, then three separate file-service replies in one real write."""
import argparse
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

from audit_cascade import audit
from run import BSIZE, Guest, build, cold, require, snapshot

PARKED = b"joint parked post-kick before completion\n"


def root_copy(disk, target):
    with disk.open("rb") as f:
        root = f.read(2000 * BSIZE)
    require(len(root) == 2000 * BSIZE, "truncated disk")
    target.write_bytes(root)


def send(g, text):
    start = len(g.output)
    g.proc.stdin.write(text.encode() + b"\n")
    g.proc.stdin.flush()
    return start


def event(g, start, prefix):
    g.wait_for(prefix, start)
    i = g.output.index(prefix, start)
    g.wait_for(b"\n", i)
    return g.output[i:g.output.index(b"\n", i)].decode()


def exercise(arch, kernel, normal, fixture, out, work):
    disk, cut = work / "disk.img", work / "cut.img"
    shutil.copyfile(fixture, disk)
    questions = random.sample(range(10000000, 100000000), 2)
    (out / "nonces.txt").write_text("\n".join(map(str, questions)) + "\n")
    with Guest(arch, kernel, disk, out / "run.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        start = send(g, "joint cascade 1")
        g.wait_for(PARKED, start)
        snapshot(g, disk, cut)
        root_copy(cut, out / "block.xv6")
        print("[1/5] virtio completion held on block 1. Writer still blocked.", flush=True)
        for nonce in questions:
            reply = event(g, send(g, str(nonce)), b"joint alive ")
            require(int(reply.split()[4]) == nonce, "probe mismatch")
            print(f"      service probe answered {nonce}", flush=True)
        for step, name in enumerate(("WRITE", "STATUS", "ACK"), 2):
            row = event(g, send(g, "go"), b"chain cut ")
            require(int(row.split()[3]) == 0x4600 + step, row)
            root_copy(disk, out / (name.lower() + ".xv6"))
            print(f"[{step}/5] {name} completed in svcfs {row.split()[2]}. Drop its reply.", flush=True)
        g.wait_for(b"\n$ ", send(g, "go"))
        require(b"joint alias DATA EOF" in g.output and b"joint FAIL" not in g.output, "live result")
    root_copy(disk, out / "final.xv6")
    for stage, image in [("block", cut), ("final", disk)]:
        cold(arch, normal, image, out / f"{stage}-boot.log", b"NEXTDATA")
        root_copy(image, out / f"{stage}-boot.xv6")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=["riscv", "loongarch"])
    ap.add_argument("out", type=Path)
    ap.add_argument("--candidate", help="use a specific Git commit, default to the local source tree")
    ap.add_argument("--repeat", type=int, default=1)
    args = ap.parse_args()
    if args.repeat < 1:
        ap.error("--repeat must be positive")
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = None
    if args.candidate:
        sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                       args.candidate + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha or 'local'} {args.arch}\n")
    print("Building", args.arch, sha or "local source", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        images = build(args.arch, sha, work, out, cascade=True)
        for i in range(args.repeat):
            folder = out if args.repeat == 1 else out / f"run-{i+1:02d}"
            folder.mkdir(exist_ok=True)
            exercise(args.arch, *images, folder, work)
            row = audit(folder)
            print(f"[5/5] PASS {args.arch} {i+1}/{args.repeat}  id={row['req']}  "
                  f"block={row['block']}  fs={row['fs']}", flush=True)
            print("      1 WRITE / 2 STATUS / 2 ACK. Shared offset 4, DATA then EOF.")
            print("      2 normal cold boots. All 7 root images match journal replay.")


if __name__ == "__main__":
    main()
