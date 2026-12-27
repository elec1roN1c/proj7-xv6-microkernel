"""Compare the ordinary and counted kernels, then remove just the invalidation in a copy."""
import argparse
import difflib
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
from stream_write.audit import FatImage, ext_file, fat_file, require, root_file

CONTROL = "4cd1984c1f3c985ad0f539f046e1cd825eecb30a"


def run(arch, rev, folder, variant):
    folder.mkdir(parents=True)
    (folder / "revision").write_text(rev + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", rev, "src"]))
        src = root / "src"
        shutil.copyfile(HERE / "readcache.c", src / "user/readcache.c")
        if variant == "stale":
            service = src / "user/svcfs.c"
            original = service.read_text()
            require(original.count("  cached = 0;") == 1, "expected one invalidation")
            broken = original.replace("  cached = 0;", "  // test: keep stale data")
            service.write_text(broken)
            (folder / "removed.diff").write_text("".join(difflib.unified_diff(
                original.splitlines(True), broken.splitlines(True), "svcfs.c", "stale.c")))
        with (folder / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", HERE / "readcount.mk",
                            f"ARCH={arch}", "UPROGS=user/_init user/_sh user/_readcache",
                            "kernel/kernel", "fs.img", "kernel/kernel-readcount"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)

        disk = root / "case.img"
        def boot(kernel, cpus, name, command):
            with Guest(arch, src / "kernel" / kernel, disk, folder / name, cpus=cpus) as g:
                g.wait_for(b"\n$ ")
                return g.shell(command)

        if variant == "stale":
            for dev in (1, 2, 3):
                shutil.copyfile(src / "fs.img", disk)
                output = boot("kernel", 1, f"stale{dev}.log", f"readcache {dev}")
                require(f"readcache stale {dev} bytes 2048".encode() in output, folder)
                if dev == 3:
                    snapshot_fat(disk, folder / "fat.gz")
                else:
                    with disk.open("rb") as f:
                        if dev == 1:
                            (folder / "root.img").write_bytes(f.read(2000*1024))
                        else:
                            f.seek(2000*1024)
                            (folder / "ext2.img").write_bytes(f.read(4096*1024))
            return
        for cpus in ((0, 1, 3, 8) if variant == "after" else (0,)):
            shutil.copyfile(src / "fs.img", disk)
            kernel = "kernel" if cpus else "kernel-readcount"
            live = boot(kernel, cpus or 1, f"live{cpus}.log", "readcache")
            require(b"readcache PASS" in live, folder / f"live{cpus}.log")
            cold = boot("kernel", cpus or 1, f"cold{cpus}.log", "readcache cold")
            require(b"readcache PASS" in cold, folder / f"cold{cpus}.log")


def audit(arch, folder, variant):
    def log(name, cpus=1, counted=False):
        s = (folder / name).read_text()
        require(s.count(" -drive file=") == 1 and "/case.img,if=none,format=raw,id=x0,cache=directsync" in s, name)
        require(f"qemu-system-{arch}64 " in s and f" -smp {cpus} " in s and
                ("kernel-readcount" in s) == counted and not re.search("panic:|kerneltrap", s), name)
        return s

    if variant == "stale":
        diff = (folder / "removed.diff").read_text().splitlines()
        require([s for s in diff if s.startswith(("- ", "+ "))] ==
                ["-  cached = 0;", "+  // test: keep stale data"], "invalidation control")
        for dev in (1, 2, 3):
            raw = log(f"stale{dev}.log")
            require(f"$ readcache {dev}\n" in raw, folder)
            require(f"readcache stale {dev} bytes 2048\nreadcache FAIL {dev} overwrite\n" in raw
                    and raw.count("FAIL") == 1 and "readcache PASS" not in raw, folder)
            want = bytearray((dev*53 + 7 + i*37 + i//512*23) % 251 for i in range(2048))
            want[:4] = b"NEW!"
            if dev == 1:
                got = root_file((folder / "root.img").read_bytes(), "cache")[1]
            elif dev == 2:
                got = ext_file(folder / "ext2.img", "cache")[1]
            else:
                got = fat_file(FatImage(folder / "fat.gz"), "cache")[1]
            require(got == want, (dev, "overwrite absent on disk"))
        print(arch, "3 stale replies, 3 correct stopped disks after removing invalidation")
        return

    for cpus in ((0, 1, 3, 8) if variant == "after" else (0,)):
        raw = log(f"live{cpus}.log", cpus or 1, not cpus)
        cold = log(f"cold{cpus}.log", cpus or 1)
        require(raw.split(" -drive file=")[1].splitlines()[0] ==
                cold.split(" -drive file=")[1].splitlines()[0], (folder, "different disks"))
        require("$ readcache\n" in raw and "$ readcache cold\n" in cold and
                "readcache sample" not in cold and "readcache replace" not in cold, folder)
        for name, text in (("live", raw), ("cold", cold)):
            require(text.count("readcache PASS\n") == 1 and "FAIL" not in text and
                    re.findall(f"^readcache {name} ([0-9]+) OK$", text, re.M) == ["1","2","3"], folder)
        events = re.findall(r"^readcache replace (\d+) (\d+) (\d+)$", raw, re.M)
        require(len(events) == 3 and all(int(d) == i+1 and int(new) > int(old) > 0 and
                (not i or old == events[i-1][2]) for i, (d, old, new) in enumerate(events)), events)
        if cpus:
            require("readcache sample" not in raw, folder)
            continue
        samples = re.findall(r"^readcache sample (\d+) (\d+) (\d+)$", raw, re.M)
        require([int(d) for d, n, k in samples] == [1]*10 + [2]*10 + [3]*10, samples)
        for dev in (1, 2, 3):
            rows = [(int(n), int(k)) for d,n,k in samples if int(d) == dev]
            per = 4 if dev == 3 else 2
            require([n for n, k in rows] == [4, per, per + 2] + [per]*7, rows)
            fetches = [k for _, k in rows]
            for i in range(9):
                hit = variant == "after" and i in (1, 2, 4)
                require((fetches[i] == 0) == hit, (folder, dev, i, rows))
            print(arch, variant, dev, "block calls", fetches)
    return [(int(n), int(k)) for d, n, k in samples]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", metavar="REV")
    args = parser.parse_args()
    rev = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                  args.build + "^{commit}"], text=True).strip() if args.build else None
    pins = set()
    reference = {}
    for arch in ("riscv", "loongarch"):
        for variant in ("before", "after", "stale"):
            d = args.out.resolve() / arch / variant
            if rev:
                run(arch, CONTROL if variant == "before" else rev, d, variant)
            sha = (d / "revision").read_text().strip()
            if variant == "before":
                require(sha == CONTROL, d)
            else:
                require(sha != CONTROL and re.fullmatch("[0-9a-f]{40}", sha), d)
                pins.add(sha)
            rows = audit(arch, d, variant)
            if variant == "stale":
                continue
            require(reference.setdefault(variant, rows) == rows, (d, "architecture mismatch"))
            if variant == "before":
                before = rows
            else:
                for i, ((n0, k0), (n, k)) in enumerate(zip(before, rows)):
                    # After reclaim, a tag collision may evict part of the new file.
                    if i % 10 == 9:
                        require(k <= k0, (d, i, k0, k))
                    elif i % 10 not in (1, 2, 4):
                        require(k == k0, (d, i, k0, k))
                    require(n == n0, (d, i, n0, n))
    require(len(pins) == 1, pins)
