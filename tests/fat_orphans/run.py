"""Interrupt real guest writes to deleted files, then reboot an ordinary kernel."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from service.fat_snapshot import snapshot_fat
from audit import audit, require, FatImage, OFFSET, variants

CONTROL = "f38e7a30bad5d0681e4477ad3fe373318f2774b1"


def ordinary(arch, kernel, disk, out, mode):
    with Guest(arch, kernel, disk, out / f"{mode}.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        if mode == "park":
            start = len(g.output)
            g.proc.stdin.write(b"orphan park\n")
            g.proc.stdin.flush()
            g.wait_for(b"\norphan parked\n", start)
        else:
            result = g.shell("orphan " + mode)
            require(f"orphan {mode} PASS\n".encode() in result, g.serial)
    snapshot_fat(disk, out / f"{mode}.gz")


def trace(arch, kernel, disk, out, mode):
    # One completed write per stop. While the writer waits for a key,
    # take the physical 1 KiB block from the host, never guest memory.
    out.mkdir()
    start = disk.read_bytes()[OFFSET:]
    current = bytearray(start)
    with Guest(arch, kernel, disk, out / "trace.log", cpus=3) as g, disk.open("rb", buffering=0) as image:
        g.wait_for(b"\n$ ")
        pos = len(g.output)
        g.proc.stdin.write(f"orphan {mode}\n".encode())
        g.proc.stdin.flush()
        while True:
            g.wait_for(b"\norphan ", pos)
            pos = g.output.index(b"\norphan ", pos) + 1
            g.wait_for(b"\n", pos)
            line = bytes(g.output[pos:]).splitlines()[0].decode()
            pos += len(line)
            if line == "orphan extended":
                continue
            if line == "orphan gap ready":
                snapshot_fat(disk, out / "short.gz")
                current = bytearray(FatImage(out / "short.gz").data)
                g.proc.stdin.write(b"g\n")
                g.proc.stdin.flush()
                continue
            if line == f"orphan {mode} PASS":
                break
            match = re.fullmatch(r"orphan disk (\d+) (\d+)", line)
            require(match, line)
            seq, block = map(int, match.groups())
            offset = block * 1024
            image.seek(OFFSET + offset)
            data = image.read(1024)
            require(len(data) == 1024, "short block")
            current[offset:offset+1024] = data
            (out / f"{seq}.blk").write_bytes(data)
            if mode == "swap" and block == 1040 and b"NEW        " in data[:512]:
                break  # Stop before the creator can return or write file data.
            g.proc.stdin.write(b"g\n")
            g.proc.stdin.flush()
    require(current == disk.read_bytes()[OFFSET:], "unrecorded disk change")
    (out / "end.sha256").write_text(sha256(current).hexdigest() + "\n")


def restarts(arch, kernel, disk, out, initial):
    current = bytearray(initial)
    for seq, block in re.findall(r"^orphan disk (\d+) (\d+)$", (out / "trace.log").read_text(), re.M):
        off = int(block) * 1024
        current[off:off+1024] = (out / (seq + ".blk")).read_bytes()
        with disk.open("r+b") as image:
            image.seek(OFFSET)
            image.write(current)
        case = out / seq
        case.mkdir()
        mode = "kept" if b"OLD        " in current[2080*512:2081*512] else "gone"
        if out.name == "gap" and mode == "kept":
            mode = "empty"
        ordinary(arch, kernel, disk, case, "reuse" if out.name == "recovery" else mode)


def run(arch, sha, out, control, extra=None):
    out.mkdir(parents=True)
    (out / "revision").write_text(sha + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", sha, "src"]))
        shutil.copyfile(HERE / "guest.c", src / "user/orphan.c")
        with (out / "build.log").open("wb") as f:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", HERE / "test.mk", "ARCH=" + arch,
                            "UPROGS=user/_init user/_sh user/_orphan", "kernel/kernel", "kernel/kernel-orphan",
                            "fs.img"], cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)
        disk = src / "fs.img"
        kernel, special = src / "kernel/kernel", src / "kernel/kernel-orphan"
        ordinary(arch, kernel, disk, out, "seed")
        fixture = disk.read_bytes()
        if extra:
            extra(arch, kernel, special, disk, out, fixture)
            return
        ordinary(arch, kernel, disk, out, "park")
        ordinary(arch, kernel, disk, out, "reuse")
        if not control:
            disk.write_bytes(fixture)
            trace(arch, special, disk, out / "live", "trace")
            restarts(arch, kernel, disk, out / "live", fixture[OFFSET:])
            disk.write_bytes(fixture)
            trace(arch, special, disk, out / "gap", "gap")
            restarts(arch, kernel, disk, out / "gap", FatImage(out / "gap/short.gz").data)
            # Cut a second time while the original two deleted files are reclaimed.
            partial = FatImage(out / "park.gz").data
            disk.write_bytes(fixture[:OFFSET] + partial)
            trace(arch, special, disk, out / "recovery", "replay")
            restarts(arch, kernel, disk, out / "recovery", partial)
            disk.write_bytes(fixture)
            ordinary(arch, kernel, disk, out, "nested")
            nested = FatImage(out / "nested.gz").data
            for scenario, mode, data in variants(fixture[OFFSET:], partial, nested):
                folder = out / scenario
                folder.mkdir()
                disk.write_bytes(fixture[:OFFSET] + data)
                ordinary(arch, kernel, disk, folder, mode)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--build")
    opt = ap.parse_args()
    for a in ("riscv", "loongarch"):
        for mode, ref in (("before", CONTROL), ("after", opt.build)):
            dest = opt.folder / a / mode
            if opt.build:
                rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                               ref + "^{commit}"], text=True).strip()
                run(a, rev, dest, mode == "before")
            if mode == "before":
                require((dest / "revision").read_text().strip() == CONTROL, "control")
            audit(a, dest, mode == "before")
