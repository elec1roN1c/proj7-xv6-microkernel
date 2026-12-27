"""Build ordinary kernels; boot fresh and reboot the same disk for each trace."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from stream_write.run import mount
from service.fat_snapshot import snapshot_fat
from model import SEEDS, plan


def exercise(arch, src, folder, cpus):
    disk = src / "fs.img"
    try:
        for mode in ("live", "cold"):
            with Guest(arch, src / "kernel/kernel", disk, folder / (mode+".log"), cpus=cpus) as g:
                mount(g, mode == "live")
                for dev in (1, 2, 3):
                    log = g.shell(f"fsmodel {mode} {dev}")
                    if f"fsmodel {mode} {dev} bytes=".encode() not in log or b"FAIL" in log:
                        raise ValueError(g.serial)
    finally:
        # Retain the stopped disk even on an unexpected guest failure.
        with disk.open("rb") as f:
            (folder / "root.img").write_bytes(f.read(2000 * 1024))
            (folder / "ext2.img").write_bytes(f.read(4096 * 1024))
        snapshot_fat(disk, folder / "fat.gz")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=("riscv", "loongarch"))
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--cpus", type=int, choices=(1, 3, 8))
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=ROOT, text=True).strip()
    (out / "revision").write_text(sha + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        tar = Path(tmp) / "src.tar"
        subprocess.run(["git", "archive", "--output", tar, sha, "src"], cwd=ROOT, check=True)
        with tarfile.open(tar) as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "fsmodel.c", src / "user/fsmodel.c")
        with (out / "build.log").open("wb") as log:
            for seed in SEEDS if args.seed is None else [args.seed]:
                (src / "user/_steps").write_bytes(plan(seed))
                subprocess.run(["make", "-j4", f"ARCH={args.arch}",
                                "UPROGS=user/_init user/_sh user/_mkdir user/_mount user/_fsmodel user/_steps",
                                "kernel/kernel", "fs.img"], cwd=src, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
                fixture = src / "fresh.img"
                (src / "fs.img").rename(fixture)
                for cpus in [args.cpus] if args.cpus else (1, 3, 8):
                    folder = out / f"{seed}-{cpus}"
                    folder.mkdir()
                    shutil.copyfile(fixture, src / "fs.img")
                    exercise(args.arch, src, folder, cpus)
                    print(args.arch, seed, cpus, "recorded", flush=True)


if __name__ == "__main__":
    main()
