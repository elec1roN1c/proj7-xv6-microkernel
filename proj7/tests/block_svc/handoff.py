"""Cross-hart interrupt mask hand-off on the LoongArch eight-vCPU board."""
import argparse
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def check(out, control):
    text = (out / "serial.log").read_text()
    rows = re.findall(r"^irqhandoff line=(\d+) hart=(\d+) stopped=(\d+) open=(\d+) enabled=(\d+)$",
                      text, re.M)
    expected = [(line, cpu, 1, 1, int(not control or cpu < 4)) for line in (17, 2)
                for cpu in range(8)]
    if ([tuple(map(int, row)) for row in rows] != expected or "-smp 8 " not in text
            or "init: starting sh" not in text or "blkprobe: PASS" not in text or "FAIL" in text):
        raise ValueError(out / "serial.log")
    print(out.name, sum(int(r[-1]) for r in rows), "of 16 routes enabled, probe PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", metavar="REV")
    parser.add_argument("--control", action="store_true",
                        help="expect the QEMU 8.2.2 pre-fix signature")
    args = parser.parse_args()
    out = args.out.resolve()
    if args.build:
        out.mkdir(parents=True)
        sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                       args.build + "^{commit}"], text=True).strip()
        (out / "revision").write_text(sha+"\n")
        with tempfile.TemporaryDirectory() as tmp:
            tar = Path(tmp) / "src.tar"
            subprocess.run(["git", "archive", "--output", tar, sha, "src"], check=True)
            with tarfile.open(tar) as t:
                t.extractall(tmp, filter="data")
            src = Path(tmp) / "src"
            with (out / "build.log").open("wb") as log:
                subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "handoff.mk"),
                                "ARCH=loongarch", "UPROGS=user/_init user/_sh user/_blkprobe",
                                "kernel/kernel-handoff", "fs.img"], cwd=src,
                               stdout=log, stderr=subprocess.STDOUT, check=True)
            with Guest("loongarch", src / "kernel/kernel-handoff", src / "fs.img",
                       out / "serial.log", cpus=8) as guest:
                guest.wait_for(b"\n$ ")
                guest.shell("blkprobe")
    check(out, args.control)


if __name__ == "__main__":
    main()
