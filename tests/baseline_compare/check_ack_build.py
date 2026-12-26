"""Compare the default and folded ELF load images independently of debug information."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from ack_queue import START, TOGETHER, SECTOR, gitref, require
from release.footprint import ROOT, loads

BEFORE = "c267c1bd27b9764015b3584b52cf7d0b9f2a341e"


def build(rev, arch, flags):
    with tempfile.TemporaryDirectory() as tmp:
        archive = subprocess.check_output(["git", "archive", rev, "src"], cwd=ROOT)
        subprocess.run(["tar", "-xf", "-", "-C", tmp], input=archive, check=True)
        src = Path(tmp) / "src"
        subprocess.run(["make", "-j4", "ARCH=" + arch, "CPPFLAGS=" + flags, "kernel/kernel"],
                       cwd=src, check=True, stdout=subprocess.DEVNULL)
        return loads((src / "kernel/kernel").read_bytes())


def digest(image):
    machine, entry, segments = image
    h = hashlib.sha256(struct.pack("<HQQ", machine, entry, len(segments)))
    for flags, va, pa, size, data in segments:
        h.update(struct.pack("<I4Q", flags, va, pa, size, len(data)))
        h.update(data)
    return h.hexdigest()


def check(pin):
    for arch in ("loongarch", "riscv"):
        for mode, flags in (("default", ""), ("wide", TOGETHER), ("narrow", TOGETHER + SECTOR)):
            base = START if not flags else BEFORE
            old, new = (build(sha, arch, flags) for sha in (base, pin))
            print(arch, mode, base, digest(old), pin, digest(new), flush=True)
            require(old == new, (arch, mode, "different PT_LOAD contents or layout"))


if __name__ == "__main__":
    check(gitref(sys.argv[1] + "^{commit}"))
