"""Check each short printf under six competing writers in a 3-CPU QEMU guest."""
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


def check(trace):
    lines = trace.decode().splitlines()
    if lines[0] != "lines" or lines[-2:] != ["lines done", "$ "] or len(lines) != 147:
        raise ValueError("incomplete output")
    for i in range(6):
        want = [f"line {i} {j} 0123456789abcdef0123456789abcdef end {i}" for j in range(24)]
        if [row for row in lines if row.startswith(f"line {i} ")] != want:
            raise ValueError(f"broken or reordered lines from writer {i}")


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
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(fileobj=io.BytesIO(subprocess.check_output(["git", "archive", sha, "src"]))) as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "lines.c", src / "user/lines.c")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", f"ARCH={args.arch}", "UPROGS=user/_init user/_sh user/_lines",
                            "kernel/kernel", "fs.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        with Guest(args.arch, src / "kernel/kernel", src / "fs.img", out / "lines.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            for i in range(3):
                check(g.shell("lines"))
                print(args.arch, i, "144 lines PASS", flush=True)


if __name__ == "__main__":
    main()
