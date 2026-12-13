"""Cold-boot checks for xv6 inode persistence and optional kernel stack sampling."""
import argparse
import io
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def inject(path, marker, extra):
    text = path.read_text()
    if text.count(marker) != 1:
        raise ValueError(f"unexpected probe site in {path}")
    path.write_text(text.replace(marker, marker + extra))


def sample_stack(src):
    inject(src / "kernel/proc.c", "  p->context.sp = p->kstack + PGSIZE;",
           "\n  memset((void*)p->kstack, 0xa5, PGSIZE);")
    inject(src / "kernel/syscall.c", "    p->trapframe->a0 = syscalls[num]();", """
    if(num == SYS_uptime || num == SYS_fs_write_request){
      uchar *base = (uchar*)p->kstack;
      int n = 0;
      while(n < PGSIZE && base[n] == 0xa5)
        n++;
      printf("inodecheck: stack %s %d\\n", p->name, n);
    }""")


def disk_inode(disk, ino):
    with disk.open("rb") as f:
        f.seek(1024)
        magic, _, _, count, _, log, table, bitmap = struct.unpack("<8I", f.read(32))
        f.seek(log * 1024)
        if magic != 0x10203040 or not 0 < ino < count or f.read(4) != bytes(4):
            raise ValueError("invalid root image or pending journal")
        f.seek(table * 1024 + ino * 64)
        kind, _, _, links, size, *blocks = struct.unpack("<4HI13I", f.read(64))
        if (kind, links, size) != (2, 1, 0):
            raise ValueError("unexpected inode metadata")
        if blocks[0]:
            f.seek(bitmap * 1024 + blocks[0] // 8)
            if not f.read(1)[0] & (1 << (blocks[0] % 8)):
                raise ValueError("allocated block absent from bitmap")
        return blocks


def run(args, src, out):
    if args.stack:
        sample_stack(src)
    shutil.copyfile(HERE / "inodecheck.c", src / "user/inodecheck.c")
    overlay = src.parent / "check.mk"
    overlay.write_text("UPROGS += user/_inodecheck\nfs.img: user/_inodecheck\n"
                       "user/_inodecheck: private LDFLAGS += --strip-debug\n"
                       "kernel/fs.o: private CFLAGS += -fstack-usage\n")
    with (out / "build.log").open("wb") as log:
        subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(overlay),
                        f"ARCH={args.arch}", "kernel/kernel", "fs.img"], cwd=src,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    usage = (src / "kernel/fs.su").read_text()
    frame, = re.findall(r":iupdate\s+(\d+)\s+static", usage)
    print(f"{args.arch} iupdate frame {frame} bytes")
    disk = src / "fs.img"
    for phase in ("seed", "truncate", "regrow", "verify"):
        with Guest(args.arch, src / "kernel/kernel", disk, out / f"{phase}.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            log = g.shell(f"inodecheck {phase}").decode()
        if f"inodecheck: PASS {phase}\n" not in log:
            raise ValueError(log)
        if phase == "seed":
            ino = int(re.search(r"inodecheck: empty (\d+)", log)[1])
            blocks = disk_inode(disk, ino)
            if not blocks[0] or any(blocks[1:]):
                raise ValueError("lost allocation with unchanged size")
            print(f"empty inode {ino}, block {blocks[0]} allocated, size 0")
        elif phase == "truncate":
            ino = int(re.search(r"inodecheck: truncated (\d+)", log)[1])
            if any(disk_inode(disk, ino)):
                raise ValueError("residual mapping after truncate")
        if args.stack:
            for name in (("inodecheck", "svcfs") if phase == "seed" else ("inodecheck",)):
                samples = re.findall(rf"inodecheck: stack {name} (\d+)", log)
                if not samples or min(map(int, samples)) <= 0:
                    raise ValueError(f"missing or exhausted stack: {log}")
                print(f"{phase} {name} untouched prefix {min(map(int, samples))} bytes")
        print(f"{phase} PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--stack", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    print(f"{sha} {args.arch} stack={args.stack}", flush=True)
    archive = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory(prefix="inodecheck-") as tmp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(tmp, filter="data")
        run(args, Path(tmp) / "src", args.out.resolve())


if __name__ == "__main__":
    main()
