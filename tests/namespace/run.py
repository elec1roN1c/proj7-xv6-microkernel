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
from service.fat_snapshot import snapshot_fat
from stream_write.run import mount


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=["riscv", "loongarch"])
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    ap.add_argument("--topology", choices=("control", "check"))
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
        if args.topology:
            shutil.copyfile(HERE / "topology.c", src / "user/topology.c")
            with (out / "build.log").open("wb") as log:
                subprocess.run(["make", "-j4", f"ARCH={args.arch}",
                                "UPROGS=user/_init user/_sh user/_topology", "kernel/kernel", "fs.img"],
                               cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            with Guest(args.arch, src/"kernel/kernel", src/"fs.img", out/"live.log", cpus=3) as g:
                g.wait_for(b"\n$ ")
                trace = g.shell("topology " + args.topology)
                if not trace.endswith(f"topology {args.topology} PASS\n$ ".encode()) or b"FAIL" in trace:
                    raise ValueError(g.serial)
                print(args.arch, trace.decode().strip(), flush=True)
            return
        shutil.copyfile(HERE / "guest.c", src / "user/nscase.c")
        (out / "slots.txt").write_text("service placement and links\n")
        shutil.copyfile(HERE / "mixed.c", src / "user/mixed.c")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-ns", "kernel/kernel-claim", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        disk = src / "test.img"
        for mode in ("choice", "normal", "fault", "cold", "live", "reboot"):
            if mode not in ("cold", "reboot"):
                shutil.copyfile(src / "fs.img", disk)
            kernel = src / "kernel" / {"fault": "kernel-ns", "choice": "kernel-claim"}.get(mode, "kernel")
            with Guest(args.arch, kernel, disk, out / f"{mode}.log", cpus=3) as g:
                mount(g, mode not in ("cold", "reboot"))
                if mode in ("live", "reboot"):
                    for path in ("/", "/mnt", "/fat"):
                        trace = g.shell(f"mixed {path} {mode}")
                        if f"mixed {path} {mode} PASS 4 x 3 x 1031\n".encode() not in trace:
                            raise ValueError(g.serial)
                        print(args.arch, mode, path, "4 clients PASS", flush=True)
                    continue
                for dev in (1, 2, 3):
                    trace = g.shell(f"nscase {dev} {mode}")
                    marker = f"choice app {dev} " if mode == "choice" else f"namespace {dev} {mode} PASS\n"
                    if marker.encode() not in trace:
                        raise ValueError(g.serial)
                    print(args.arch, mode, dev, "PASS", flush=True)

        with disk.open("rb") as f:
            (out / "mix.xv6").write_bytes(f.read(2000 * 1024))
            (out / "mix.ext2").write_bytes(f.read(4096 * 1024))
        snapshot_fat(disk, out / "mix.fat.gz")


if __name__ == "__main__":
    main()
