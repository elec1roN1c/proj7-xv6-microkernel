"""Check a committed write across sender exit, an uncertain STATUS and alias takeover."""

import argparse
import io
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def inspect(disk, inodes, contents, fields):
    with disk.open("rb") as f:
        f.seek(1024)
        sb = f.read(1024)
        magic, _, _, _, _, logstart, inostart, _ = struct.unpack_from("<8I", sb)
        receipt = struct.unpack_from("<IIQIIIi", sb, 64)
        if magic != 0x10203040 or receipt != (0x31525746, *fields):
            raise ValueError(f"unexpected receipt {receipt}")
        f.seek(logstart * 1024)
        if f.read(4) != bytes(4):
            raise ValueError("nonempty journal")
        for ino, expected in zip(inodes, contents):
            f.seek(inostart * 1024 + ino * 64)
            kind, _, _, _, size, block = struct.unpack("<4H2I", f.read(16))
            f.seek(block * 1024)
            if kind != 2 or size != len(expected) or f.read(size) != expected:
                raise ValueError(f"unexpected data for inode {ino}")
    print("disk", fields, contents, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output(
        [*git, "rev-parse", "--verify", args.candidate + "^{commit}"], text=True
    ).strip()
    print("candidate", sha, flush=True)
    with tempfile.TemporaryDirectory(prefix="owner-check-") as tmp:
        work = Path(tmp)
        with tarfile.open(
            fileobj=io.BytesIO(subprocess.check_output([*git, "archive", sha, "src"]))
        ) as t:
            t.extractall(work, filter="data")
        src = work / "src"
        shutil.copyfile(HERE / "owner.c", src / "user/owner.c")
        mk = work / "owner.mk"
        mk.write_text(
            "UPROGS += user/_owner\nfs.img: user/_owner\nuser/_owner: private LDFLAGS += --strip-debug\n"
        )
        make = ["make", "-j4", "-f", "Makefile", "-f", str(mk), "ARCH=" + args.arch]
        normal = work / "ordinary-kernel"
        kernel, disk = src / "kernel/kernel", src / "fs.img"
        with (out / "build.log").open("wb") as log:
            subprocess.run(
                make + ["kernel/kernel", "fs.img"], cwd=src, stdout=log, stderr=log, check=True
            )
            shutil.copyfile(kernel, normal)
            subprocess.run(
                ["git", "apply", "--unidiff-zero", str(HERE / "owner.patch")], cwd=work, check=True
            )
            subprocess.run(make + ["kernel/kernel"], cwd=src, stdout=log, stderr=log, check=True)
        late_disk = work / "late.img"
        shutil.copyfile(disk, late_disk)
        with Guest(args.arch, kernel, disk, out / "run.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            g.proc.stdin.write(b"owner\n")
            g.proc.stdin.flush()
            for stage in ("held", "alias"):
                g.wait_for(f"owner checkpoint {stage}\n".encode())
                lines = bytes(g.output).decode().replace("\r", "")
                inodes = tuple(map(int, re.search(r"owner files (\d+) (\d+)", lines).groups()))
                original = int(re.search(r"op=17922 app=\d+ id=(\d+) off=4 result=4", lines)[1])
                fields = (
                    (1, original, inodes[0], 4, 4, 4)
                    if stage == "held"
                    else (2, original + 1, inodes[0], 8, 1, 1)
                )
                data = (b"headtail" if stage == "held" else b"headtail!", b"BASE")
                g.proc.send_signal(signal.SIGSTOP)
                try:
                    _, status = os.waitpid(g.proc.pid, os.WUNTRACED)
                    if not os.WIFSTOPPED(status):
                        raise RuntimeError("guest not parked")
                    inspect(disk, inodes, data, fields)
                finally:
                    g.proc.send_signal(signal.SIGCONT)
                g.proc.stdin.write(b"go\n")
                g.proc.stdin.flush()
            g.wait_for(b"owner PASS\n")
            lines = bytes(g.output).decode().replace("\r", "")
            events = [
                tuple(map(int, x))
                for x in re.findall(
                    r"ownerprobe op=(\d+) app=(\d+) id=(\d+) off=(\d+) result=(-?\d+)", lines
                )
            ]
            events_old = [(op, ret) for op, _, req, _, ret in events if req == original]
            if events_old != [(0x4602, 4), (0x4603, -3), (0x4603, 4), (0x4604, 4)]:
                raise ValueError(f"unexpected recovery for original request: {events_old}")
            new_id = events[-1][2]
            if new_id >> 32 == original >> 32 or events[-1][0] != 0x4604:
                raise ValueError("different file did not finish its own request")
        inspect(disk, inodes, (b"headtail!", b"?ASE"), (2, new_id, inodes[1], 0, 1, 1))
        with Guest(args.arch, normal, disk, out / "reboot.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            if b"owner reboot PASS\n" not in g.shell("owner check"):
                raise ValueError("ordinary reboot failed")
        print(args.arch, "owner handoff PASS", flush=True)
        with Guest(args.arch, kernel, late_disk, out / "late.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            raw = g.shell("owner late").decode()
            match = re.search(r"owner late alias-read=(-?\d+) byte=(\d+) expected=EOF", raw)
            if not match:
                raise ValueError("missing alias read result")
        with Guest(args.arch, normal, late_disk, out / "late-reboot.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            if b"owner late reboot PASS\n" not in g.shell("owner late-check"):
                raise ValueError("late completion disk check failed")
        if match.groups() != ("0", "0"):
            print(
                f"{args.arch} late completion FAIL: alias read {match[1]} byte, value {match[2]}, expected EOF",
                flush=True,
            )
            return 2
        print(args.arch, "late completion PASS")
        return 0


if __name__ == "__main__":
    sys.exit(main())
