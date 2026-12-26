"""Repeat the actual 32817/1 interrupted call and compare with the two retained FAT images."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
from struct import unpack_from
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest
from stream_write.run import mount
from stream_write.audit import FatImage, fat_file, require, root_file
from service.fat_snapshot import snapshot_fat
from fs_model.model import plan, RESULT, STEP, Model
from fs_model.layout import root_allocation, fat_allocation

# Uncompressed FAT partitions retained in the geometry campaign under
# incidents/fat and disks/copy. Only the format marker and live log differ.
STOPPED = "03b9ca724204c502462e5050c9ddaec2a4d965331af5718de8419663fb3388cc"
CLEAN = "6e3f0d1b777e7f452425c6e91fdd7025ecb9910b1b8406941af77b6daa385b46"
LEDGER = 15 * 1024
ROOT = 2000 * 1024


def run(arch, out, rev):
    out.mkdir(parents=True)
    (out / "revision").write_text(rev + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", rev, "src"]))
        test = (HERE.parent / "fs_model/fsmodel.c").read_text()
        line = "      rc = write(fd[a], data, s.n);"
        require(test.count(line) == 1, "write marker")
        (src / "user/fsmodel.c").write_text(test.replace(line, '''      if(i == 951)
        printf("issued %d %d %d\\n", i, a, s.n);
''' + line))
        (src / "user/_steps").write_bytes(plan(32817))
        disk, kernel = src / "fs.img", src / "kernel/kernel"
        with (out / "build.log").open("wb") as f:
            cmd = ["make", "-j4", "ARCH=" + arch,
                   "UPROGS=user/_init user/_sh user/_mkdir user/_mount user/_fsmodel user/_steps",
                   "kernel/kernel"]
            subprocess.run(cmd + ["fs.img"], cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)
            normal = src / "normal"
            kernel.rename(normal)
            target = src / "kernel/fat32.c"
            code = target.read_text()
            line = "  return fat32_sync_inode(ip) < 0 ? -1 : count;"
            require(code.count(line) == 1, "stop marker")
            target.write_text(code.replace(line, '''  if(!ip->nlink && off == 12288 && count == 512){
    extern int consoleread(int, uint64, int);
    char c;
    printf("stopped at %d\\n", ip->size);
    consoleread(0, (uint64)&c, 1);
    panic("unexpected resume");
  }
''' + line))
            subprocess.run(cmd, cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)
        try:
            with Guest(arch, kernel, disk, out / "live.log") as g:
                mount(g, True)
                start = len(g.output)
                g.proc.stdin.write(b"fsmodel live 3\n")
                g.proc.stdin.flush()
                g.wait_for(b"\nstopped at 12800\n", start)
        finally:
            snapshot_fat(disk, out / "cut.gz")
        with Guest(arch, normal, disk, out / "cold.log") as g:
            mount(g, False)
            g.shell("fsmodel cold 3")
        snapshot_fat(disk, out / "cold.gz")
        with disk.open("rb") as f:
            (out / "root.img").write_bytes(f.read(ROOT))


def audit(arch, out):
    root = (out / "root.img").read_bytes()
    root_allocation(root)
    steps = root_file(root, "steps")[1]
    require(steps == plan(32817), "operation tape")
    m = Model(3)
    for i, (op, a, b, n) in enumerate(STEP.iter_unpack(steps)):
        if i == 951:
            require((op, a, n, m.fd[a].pos) == (b"w", 4, 1031, 11953), "action")
            break
        m.apply(i, op.decode(), a, b, n)
    expected = bytearray()
    for i in range(6):
        data = m.files.get(i)
        expected += RESULT.pack(-1) if data is None else RESULT.pack(len(data)) + data
    for mode in ("live", "cold"):
        serial = (out / (mode + ".log")).read_text()
        require(serial.startswith(f"qemu-system-{arch}64 ") and " -smp 1 " in serial and
                "cache=directsync" in serial and "init: required svcfs ready" in serial and
                not any(x in serial for x in ("FAIL", "panic:", "kerneltrap")), mode)
        if mode == "live":
            require("$ fsmodel live 3\n" in serial and serial.count("replace 3 ") == 3 and
                    "issued 951 4 1031\nstopped at 12800\n" in serial and
                    "fsmodel live 3 bytes=" not in serial, "cut")
        else:
            require("$ fsmodel cold 3\nfsmodel cold 3 bytes=1598\n$ " in serial and
                    root_file(root, "cold3")[1] == expected, "cold data")
    for name, digest in (("cut", STOPPED), ("cold", CLEAN)):
        fat = FatImage(out / (name + ".gz"))
        data = bytearray(fat.data)
        for base in (0, 6*512):
            require(data[base+3:base+11] == b"P7XV6O01", "project label")
            data[base+3:base+11] = b"MSDOS5.0"
        if name == "cut":
            heads = unpack_from("<50I", data, LEDGER)
            require(sorted(filter(bool, heads)) == [24, 28] and
                    data[LEDGER:LEDGER+220] == data[LEDGER+220:LEDGER+440] and
                    not any(data[LEDGER+200:LEDGER+220]), "orphan heads")
            data[LEDGER:LEDGER+440] = bytes(440)
        else:
            fat_allocation(fat)
            for i, value in m.files.items():
                require(fat_file(fat, f"q{i}")[1] == value, "live file")
        require(sha256(data).hexdigest() == digest, (name, sha256(data).hexdigest()))
    print(arch, "32817/1 step 951, original cut and recovered volume reproduced, 39 clusters reclaimed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--build")
    opt = ap.parse_args()
    for arch in ("riscv", "loongarch"):
        case = opt.folder / arch
        if opt.build:
            sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                           opt.build + "^{commit}"], text=True).strip()
            run(arch, case, sha)
        audit(arch, case)
