"""Count completed 1 KiB FAT writes with and without orphan tracking, on one build."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from run import HERE, OFFSET, ordinary, trace
from audit import FatImage, fat_allocation, fat_file, log_ok, require

LABELS = {"legacy": b"MSDOS5.0", "tracked": b"P7XV6O01"}


def relabel(image, base, label):
    for pos in (base+3, base+6*512+3):
        require(image[pos:pos+8] == LABELS["tracked"], "unexpected OEM")
        image[pos:pos+8] = label


def run(arch, out, revision):
    out.mkdir(parents=True)
    (out / "revision").write_text(revision + "\n")
    (out / "tree").write_bytes(subprocess.check_output(["git", "rev-parse", revision + ":src"]))
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["tar", "-xf", "-", "-C", tmp], check=True,
                       input=subprocess.check_output(["git", "archive", revision, "src"]))
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "cost.c", src / "user/orphan.c")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", HERE / "test.mk", "ARCH=" + arch,
                            "UPROGS=user/_init user/_sh user/_orphan", "kernel/kernel-orphan", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        kernel, disk = src / "kernel/kernel-orphan", src / "fs.img"
        ordinary(arch, kernel, disk, out, "seed")
        seed = disk.read_bytes()
        for mode, label in LABELS.items():
            image = bytearray(seed)
            relabel(image, OFFSET, label)
            disk.write_bytes(image)
            trace(arch, kernel, disk, out / mode, "cost")
            (out / mode / "start.sha256").write_text(sha256(image[OFFSET:]).hexdigest() + "\n")


def audit(arch, out, original):
    log_ok(arch, out / "seed.log", "seed", "orphan seed PASS\n$ ")
    seed = FatImage(out / "seed.gz")
    fat_allocation(seed)
    require((seed.fat, seed.start) == (16*1024, 1040*1024), "fixture geometry")
    for mode, label in LABELS.items():
        case = out / mode
        current = bytearray(seed.data)
        relabel(current, 0, label)
        require(sha256(current).hexdigest() == (case / "start.sha256").read_text().strip(), mode)
        expected = current.copy()
        log = log_ok(arch, case / "trace.log", "cost", "orphan cost PASS\n")
        lines = iter(log.split("$ orphan cost\n")[1].splitlines())
        serial = 0
        for n in (1, 2, 8):
            name = f"C{n}"
            _, payload, chain = fat_file(seed, name)
            require(payload == bytes([n]) * (512*n), name)
            slot = seed.start + seed.data[seed.start:seed.start+512].index(name.encode().ljust(11))
            for phase in ("unlink", "close"):
                require(next(lines) == f"cost {phase} {n}", phase)
                if phase == "unlink":
                    expected[slot] = 0xe5
                    blocks = [1040] if mode == "legacy" else ([15, 1040, 15] if original else [15, 1040])
                else:
                    for table in (seed.fat, (seed.fat + seed.start)//2):
                        for c in chain:
                            expected[table+4*c:table+4*c+4] = bytes(4)
                    if mode == "legacy":
                        blocks = [16, 528]*(n+1)
                    elif original:
                        blocks = [15, 16, 528]*n + [15]
                    else:
                        require(chain == list(range(chain[0], chain[0]+n)) and chain[-1] < 128, name)
                        blocks = [528, 16, 15]
                start = serial
                for block in blocks:
                    serial += 1
                    require(next(lines) == f"orphan disk {serial} {block}", (case, phase, serial))
                    require(next(lines) == "g", "missing resume")
                    data = (case / f"{serial}.blk").read_bytes()
                    require(len(data) == 1024, "short write")
                    current[block*1024:(block+1)*1024] = data
                if phase == "unlink":
                    require(current[seed.fat:] == expected[seed.fat:], "premature release")
                else:
                    require(current == expected, "unexpected final disk or lingering ledger")
                print(arch, mode, n, "clusters", phase, serial-start, "writes")
        require(next(lines) == "orphan cost PASS" and log.count("orphan disk ") ==
                len(list(case.glob("*.blk"))) == serial, "incomplete trace")
        require(sha256(current).hexdigest() == (case / "end.sha256").read_text().strip(), mode)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--build")
    args = ap.parse_args()
    pin = None
    if args.build:
        pin = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                       args.build + "^{commit}"], text=True).strip()
    for arch in ("riscv", "loongarch"):
        out = args.folder / arch
        if args.build:
            run(arch, out, pin)
        revision = (out / "revision").read_text().strip()
        require(re.fullmatch("[0-9a-f]{40}", revision) and revision == (pin or revision), out)
        pin = revision
        # The first archive predates the source-tree stamp.
        original = "2f63786aa6322a4782ed1db3e44ccca97bb65dce"
        if (out / "tree").exists():
            tree = (out / "tree").read_text().strip()
            require(re.fullmatch("[0-9a-f]{40}", tree), out)
        else:
            require(revision == "743c41b39b71d84987641859c6f416f18c8400c5", "missing tree")
            tree = original
        audit(arch, out, tree == original)
