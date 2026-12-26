"""Compare ordinary and instrumented bulk writes, then read the same disks after reboot."""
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
from service.fat_snapshot import snapshot_fat
from ext2_user_map.run import fixture


def mount(g, new):
    g.wait_for(b"\n$ ")
    for name, folder, dev in [("ext2", "/mnt", 2), ("fat32", "/fat", 3)]:
        if new:
            g.shell(f"mkdir {folder}")
        if f"mount: {name} on {folder} dev {dev}\n".encode() not in g.shell(f"mount {name} {folder}"):
            raise ValueError(f"mount {name} failed")


def exercise(arch, src, out, mode, traced=False):
    disk = out / f"{mode}.img"
    if mode in ("normal", "fault", "large", "layout"):
        shutil.copyfile(src / "fs.img", disk)
    else:
        disk = out / ("fault.img" if mode == "cold" else mode.removesuffix("cold") + ".img")
    kernel = src / "kernel" / ("kernel-stream" if traced else "kernel")
    with Guest(arch, kernel, disk, out / f"{mode}.log", cpus=3) as g:
        mount(g, mode not in ("cold", "largecold"))
        if f"stream PASS {mode}\n".encode() not in g.shell(f"stream {mode}"):
            raise ValueError(f"bad guest result: {g.serial}")
    print(f"{arch} {mode} PASS", flush=True)
    if mode in ("cold", "largecold", "layoutcold"):
        with disk.open("rb") as f:
            root = f.read(2000 * 1024)
            (out / f"{mode}.ext2").write_bytes(f.read(4096 * 1024))
        if mode == "cold":
            (out / "cold.xv6").write_bytes(root)
            snapshot_fat(disk, out / "cold.fat.gz")
            if mode == "layoutcold":
                snapshot_fat(disk, out / "layout.fat.gz")
                with (out / "layout.fsck").open("wb") as log:
                    subprocess.run(["e2fsck", "-fn", out / "layoutcold.ext2"], stdout=log,
                                   stderr=subprocess.STDOUT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=["riscv", "loongarch"])
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    with tempfile.TemporaryDirectory() as tmp:
        tree = subprocess.check_output(["git", "archive", sha, "src"])
        with tarfile.open(fileobj=io.BytesIO(tree)) as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        if "#define XV6_APPEND " in (src / "kernel/fs.h").read_text():
            (out / "append.txt").write_text("4096\n")
        (out / "spans.txt").write_text("ext2 block, FAT32 cluster\n")
        shutil.copyfile(HERE / "guest.c", src / "user/stream.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={args.arch}"]
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "kernel/kernel", "kernel/kernel-stream", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        for mode in ("normal", "fault", "cold", "large", "largecold"):
            exercise(args.arch, src, out, mode, mode in ("fault", "large"))
        fixture(src)
        shutil.copyfile(src / "ext2.img", out / "sparse.ext2")
        with (src / "fs.img").open("r+b") as disk:
            disk.seek(2000*1024)
            disk.write((src / "ext2.img").read_bytes())
        exercise(args.arch, src, out, "layout", True)
        exercise(args.arch, src, out, "layoutcold")


if __name__ == "__main__":
    main()
