"""Real three-volume unlink, including stale and wrong decisions and service loss."""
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
from stream_write.run import mount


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
        shutil.copyfile(HERE / "guest.c", src / "user/nscase.c")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-ns", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        disk = src / "test.img"
        for mode in ("normal", "fault", "cold"):
            if mode != "cold":
                shutil.copyfile(src / "fs.img", disk)
            kernel = src / "kernel" / ("kernel-ns" if mode == "fault" else "kernel")
            with Guest(args.arch, kernel, disk, out / f"{mode}.log", cpus=3) as g:
                mount(g, mode != "cold")
                for dev in (1, 2, 3):
                    if f"namespace {dev} {mode} PASS\n".encode() not in g.shell(f"nscase {dev} {mode}"):
                        raise ValueError(g.serial)
                    print(args.arch, mode, dev, "PASS", flush=True)


if __name__ == "__main__":
    main()
