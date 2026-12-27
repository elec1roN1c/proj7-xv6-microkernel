#!/usr/bin/env python3
"""Measure tracked source deltas and the actual loadable images. No guest execution."""
import argparse
import hashlib
from collections import Counter
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BASE = "41290d31543e3e092c146d0bfd266f3ea16b30ce"
ORIGINAL = "641c6330369895ecdefd38256eba862221b4a33a"
PACKED = "448b3f2234e2fd54dd776f55c60f17ca3dcdd9a9"
VERSIONS = (("buaa", BASE), ("previous", ORIGINAL), ("packed", PACKED),
            ("ipc", "51eb29bb38a7d3442410131fef0e832c2d13c38c"))
STAGES = (("irq", "2f35705a05ab12e5d2aeeffa84e55cddb57cca50"),
          ("slots", "4cd1984c1f3c985ad0f539f046e1cd825eecb30a"),
          ("readcache", "e841c4da0854b19acc23e07c4ff2af32af2b1867"),
          ("volume", "229610e71910ffbc9afa3ad543cf4b95f38b4fc2"),
          ("compact", "ab443e78f17572585e65e485bc237f0fa233c876"),
          ("geometry", "f38e7a30bad5d0681e4477ad3fe373318f2774b1"),
          ("orphan", "743c41b39b71d84987641859c6f416f18c8400c5"),
          ("placement", "5795bdfdc6c0e1e5f87145f52e3d8780ea09ada9"))
SERVICES = ("svcblock", "svcconsole", "svcfs", "svcprobe", "svcsuper")
TESTS = ("blkfault", "blkinflight", "blkprobe", "consoletest", "ipctest", "proxytest",
         "svcfiledemo", "svctest", "svcprobe")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def build(out):
    out.mkdir(parents=True)
    versions = VERSIONS + STAGES
    (out / "delta.tsv").write_bytes(git("diff", "--numstat", BASE, versions[-1][1], "--", "src"))
    for name, sha in versions:
        for arch in ("riscv", "loongarch"):
            folder = out / arch / name
            folder.mkdir(parents=True)
            (folder / "revision").write_bytes(git("rev-parse", sha, sha + ":src"))
            with tempfile.TemporaryDirectory() as tmp:
                subprocess.run(["tar", "-xf", "-", "-C", tmp],
                               input=git("archive", sha, "src"), check=True)
                src = Path(tmp) / "src"
                with (folder / "build.log").open("wb") as log:
                    subprocess.run(["make", "-j4", "ARCH=" + arch, "kernel/kernel"],
                                   cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
                shutil.copyfile(src / "kernel/kernel", folder / "kernel")
                if name != "buaa":
                    for role in SERVICES:
                        shutil.copyfile(src / f"user/_{role}.elf", folder / role)


def group(path):
    if path.startswith("src/kernel/"):
        return "kernel paths incl. shared headers"
    if path.startswith("src/user/"):
        if Path(path).stem in TESTS:
            return "guest tests and probe"
        return "services and user runtime"
    return "build, mkfs, notices and runner"


def loads(image):
    if image[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected little-endian ELF64")
    machine, entry, phoff = struct.unpack_from("<H4xQQ", image, 18)
    size, count = struct.unpack_from("<HH", image, 54)
    segments = []
    for i in range(count):
        kind, flags, off, va, pa, filesz, memsz, _ = struct.unpack_from("<II6Q", image, phoff + size*i)
        if kind == 1:
            if off + filesz > len(image) or filesz > memsz:
                raise ValueError("invalid segment")
            segments.append((flags, va, pa, memsz, image[off:off+filesz]))
    if not segments:
        raise ValueError("missing loadable segments")
    return machine, entry, segments


def load_digest(image):
    """Hash the entry point and mapped segments independent of DWARF and paths."""
    machine, entry, segments = image
    h = hashlib.sha256(struct.pack("<HQQ", machine, entry, len(segments)))
    for flags, va, pa, size, data in segments:
        h.update(struct.pack("<I4Q", flags, va, pa, size, len(data)))
        h.update(data)
    return h.hexdigest()


def audit(out):
    # Earlier evidence stops before one or more stages.
    versions = VERSIONS + tuple(s for s in STAGES if (out / "riscv" / s[0]).is_dir())
    added, removed = Counter(), Counter()
    for line in (out / "delta.tsv").read_text().splitlines():
        a, b, path = line.split("\t")
        added[group(path)] += int(a)
        removed[group(path)] += int(b)
    print("src category | insertions | deletions | net physical lines")
    for k in added:
        print(k, added[k], removed[k], added[k]-removed[k], sep=" | ")
    print("all", added.total(), removed.total(), added.total()-removed.total(), sep=" | ")
    print("architecture | variant | kernel file-backed LOAD | LOAD memsz | embedded ELF bytes")
    for arch, machine in (("riscv", 243), ("loongarch", 258)):
        prior = {}
        for name, sha in versions:
            folder = out / arch / name
            if (folder / "revision").read_text().splitlines()[0] != sha:
                raise ValueError(folder)
            m, _, segments = loads((folder / "kernel").read_bytes())
            if m != machine:
                raise ValueError(folder)
            embedded = 0
            if name != "buaa":
                for role in SERVICES:
                    blob = (folder / role).read_bytes()
                    embedded += len(blob)
                    if sum(s[-1].count(blob) for s in segments) != 1:
                        raise ValueError((folder, role, "embedded copy"))
                    mapping = loads(blob)
                    if mapping[0] != machine or any(s[1] % 4096 for s in mapping[2] if s[3]):
                        raise ValueError((folder, role, "layout"))
                    if name == "previous":
                        prior[role] = mapping
                    elif ((name in ("readcache", "volume", "compact", "orphan", "placement") and role == "svcfs") or
                          (name == "geometry" and role == "svcblock")):
                        if mapping == prior[role]:
                            raise ValueError((arch, role, "unchanged service"))
                        # The loader allocates up to the last segment, rounded
                        # to a page. Stack, guard and spare pages are unchanged.
                        images = [(name, mapping)]
                        if name == "readcache":
                            images.insert(0, ("slots", prior[role]))
                        elif name == "geometry":
                            images.insert(0, ("compact", prior[role]))
                        for label, image in images:
                            end = max(s[1] + s[3] for s in image[2] if s[3])
                            print(arch, label, role, "image pages", (end+4095)//4096)
                        prior[role] = mapping
                    elif prior[role] != mapping:
                        raise ValueError((arch, role, "changed LOAD content or metadata"))
            print(arch, name, sum(len(s[-1]) for s in segments),
                  sum(s[3] for s in segments), embedded, sep=" | ")
        count = len(SERVICES) - sum(name in ("readcache", "geometry") for name, _ in versions)
        print(arch, count, "services with matching entry points, LOAD addresses, flags, sizes and bytes PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", action="store_true")
    args = parser.parse_args()
    if args.build:
        build(args.out.resolve())
    audit(args.out)
