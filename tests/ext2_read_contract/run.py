"""Exercise the production op-4 sender and svcfs, with test-only reply faults."""
import argparse
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def verify(lines):
    def events(kind):
        return [s.split()[2:] for s in lines if s.startswith(f"aread {kind} ")]

    if "aread PASS" not in lines or any("aread FAIL" in s for s in lines):
        raise ValueError("guest failed")
    hits, replies, cases = events("inject"), events("replay"), events("case")
    if len(hits) != 11 or len(cases) != 11 or len(replies) != 2:
        raise ValueError("missing or duplicate fault")
    if events("data") != [[str(i), "rc", "-1" if i == 7 else "0"]
                          for i in range(1, 11) if i != 8]:
        raise ValueError("unexpected attachment results")
    if lines.count("aread skipped attachment") != 1:
        raise ValueError("missing attachment case did not run")
    tokens = set()
    for i, (hit, case) in enumerate(zip(hits, cases), 1):
        pid, token, ino = hit[2], int(hit[4]), hit[6]
        off, size = (12288, 5) if i in (9, 10) else (0, 4)
        if hit != f"{i} pid {pid} token {token} inode {ino} off {off} len {size} dev 2".split():
            raise ValueError(hit)
        if int(ino) <= 0 or ino != hits[0][6]:
            raise ValueError("unexpected inode")
        tokens.add(token)
        rc = {8: 4, 10: 8}.get(i, -1)
        new = pid
        if i in (8, 10):
            replay = replies.pop(0)
            new = replay[2]
            if replay[:4] != [str(i), "pid", new, "token"] or new == pid:
                raise ValueError(replay)
            tokens.add(int(replay[4]))
        if case != f"{i} rc {rc} fs {pid} -> {new} OK".split():
            raise ValueError(case)
    if len(tokens) != 13 or min(tokens) < 1 << 63 or max(tokens) >= 1 << 64:
        raise ValueError("invalid or reused IPC token")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    out = args.out.resolve()
    out.mkdir(parents=True)
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    tree = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(tree)) as archive:
            archive.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/aread.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={args.arch}"]
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "ext2.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            (src / "input.bin").write_bytes(b"NEXTDATA".ljust(12285, b".") + b"DIRind01next")
            subprocess.run(["debugfs", "-w", "-R", "write input.bin aread.bin", "ext2.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            subprocess.run([*make, "kernel/kernel-aread", "fs.img"], cwd=src, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        with Guest(args.arch, src / "kernel/kernel-aread", src / "fs.img", out / "serial.txt", cpus=3) as g:
            g.wait_for(b"\n$ ")
            g.shell("mkdir /mnt")
            if b"mount: ext2 on /mnt dev 2" not in g.shell("mount ext2 /mnt"):
                raise ValueError("mount failed")
            verify(g.shell("aread").decode().splitlines())
            g.shell("cat /echo > /mnt/echo")
            bad = g.shell("/mnt/echo SHOULD_NOT_RUN").splitlines()
            if (bad.count(b"aread invalid ELF device") != 1 or b"aread data 12 rc 0" not in bad or
                    b"exec /mnt/echo failed" not in bad or b"SHOULD_NOT_RUN" in bad):
                raise ValueError("malformed ELF reply was not rejected")
            if g.shell("/mnt/echo ELF_OK").splitlines()[-2:] != [b"ELF_OK", b"$ "]:
                raise ValueError("clean exec after rejection failed")
    print(f"{sha[:7]} {args.arch} PASS: 11 read cases, 2 handoffs, 13 read tokens, ELF fail/retry")


if __name__ == "__main__":
    main()
