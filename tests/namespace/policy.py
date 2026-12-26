"""Vary only the svcfs placement policy against identical three-volume seed disks."""
import argparse
import hashlib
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


def variant(src, mode):
    def edit(s, old, new):
        if s.count(old) != 1:
            raise ValueError(old)
        return s.replace(old, new)

    if mode == "slot":
        return edit(src, "if(query->op == SVC_FS_CREATE && !query->args[1])",
                    """if(query->op == SVC_FS_CREATE && !query->args[1]){
    query->args[1] = 1;
    return;
  }
  if(query->op == SVC_FS_CREATE && query->args[1] == 1)""")
    if mode == "object":
        src = edit(src, "new_object(uint64 dev)\n{", "new_object(uint64 dev)\n{\n  int skip = 1;")
        src = edit(src, "if(!block.inodes[i % IPB].type)", "if(!block.inodes[i % IPB].type && !skip--)")
        src = edit(src, "if(!(block.data[i / 8] & (1 << (i % 8))))\n        return i + 1;",
                   "if(!(block.data[i / 8] & (1 << (i % 8))) && !skip--)\n        return i + 1;")
        src = edit(src, "if(fat_layout_load(&fs) == 0)\n      return fat_candidate(&fs);",
                   "if(fat_layout_load(&fs) == 0 && fat_candidate(&fs))\n      return fat_candidate(&fs);")
    return src


def trial(arch, src, disk, kernel, out, mode, name):
    with Guest(arch, kernel, disk, out / f"{name}.log", cpus=3) as g:
        mount(g, mode == "seed")
        for d in (1, 2, 3):
            trace = g.shell(f"nscase {d} {mode}")
            if f"policy {mode} {d} ".encode() not in trace or not trace.endswith(b" PASS\n$ "):
                raise ValueError(g.serial)
    if mode != "live":
        with disk.open("rb") as f:
            (out / f"{name}.xv6").write_bytes(f.read(2000 * 1024))
            (out / f"{name}.ext2").write_bytes(f.read(4096 * 1024))
        snapshot_fat(disk, out / f"{name}.fat.gz")
    print(arch, name, "PASS", flush=True)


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
    with tempfile.TemporaryDirectory() as tmp, (out / "build.log").open("wb") as log:
        with tarfile.open(fileobj=io.BytesIO(subprocess.check_output(["git", "archive", sha, "src"]))) as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "policy.c", src / "user/nscase.c")
        shutil.copyfile(HERE / "mixed.c", src / "user/mixed.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={args.arch}"]
        service = src / "user/svcfs.c"
        original = service.read_text()
        kernel = src / "kernel/kernel"
        seed = src / "fs.img"
        disk = src / "live.img"
        for mode in ("default", "slot", "object"):
            if mode == "default":
                subprocess.run(make + ["kernel/kernel", "fs.img"], cwd=src, stdout=log,
                               stderr=subprocess.STDOUT, check=True)
                trial(args.arch, src, seed, kernel, out, "seed", "seed")
            else:
                service.write_text(variant(original, mode))
            subprocess.run(make + ["kernel/kernel-claim"], cwd=src, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
            shutil.copyfile(seed, disk)
            objects = sorted((src / "kernel").rglob("*.o")) + sorted((src / "user").glob("_svc*.elf"))
            with (out / f"{mode}.sha256").open("w") as record:
                for path in objects + [disk]:
                    print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(src), file=record)
            trial(args.arch, src, disk, src / "kernel/kernel-claim", out, "live", mode)
            # The original kernel and service are never rebuilt for the cold boot.
            trial(args.arch, src, disk, kernel, out, "cold", mode + "-cold")


if __name__ == "__main__":
    main()
