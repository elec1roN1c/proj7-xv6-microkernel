"""Verify serviced ext2 in-place overwrite, service exit and cold readback."""
import argparse
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def shell(guest, command, expected):
    lines = guest.shell(command).decode().splitlines()
    if expected not in lines or any("ext2overwrite: FAIL" in line for line in lines):
        raise ValueError(f"{command}: expected {expected!r}; see {guest.serial}")
    return lines


def mounted(guest):
    guest.wait_for(b"\n$ ")
    shell(guest, "mount ext2 /mnt", "mount: ext2 on /mnt dev 2")


def verify_route(lines, mode):
    app, fs, blk, _ = map(int, next(line for line in lines if line.startswith("ext2overwrite: app "))
                          .split()[2::2])
    start = lines.index(f"ext2overwrite: begin {mode}")
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("ext2overwrite: write "))
    phase = lines[start + 1:end]
    requests = [line for line in phase if line.startswith("route fs ")]
    if len(requests) != 1:
        raise ValueError("ext2 overwrite did not reach SVC_FS exactly once")
    match = re.fullmatch(fr"route fs {fs} {app} {0x4605} (\d+) {mode} 4", requests[0])
    if not match:
        raise ValueError(f"unexpected ext2 service request: {requests[0]}")
    block = match[1]
    writes = [line for line in phase if re.fullmatch(r"route blk \d+ \d+ 2 .*", line)]
    expected = [] if mode == 1 else [f"route blk {fs} {blk} 2 2 {block} 1"]
    if writes != expected:
        raise ValueError(f"unexpected ext2 block writes: {writes}")
    cut = {1: "before", 2: "after"}.get(mode)
    if cut and not any(line.startswith(f"ext2overwrite: cut {cut} token ") for line in phase):
        raise ValueError(f"did not observe the {cut} service exit")
    return block


def trial(arch, src, out, mode, observed):
    case = out / f"{'observed' if observed else 'ordinary'}-{mode}"
    case.mkdir()
    image = case / "disk.img"
    shutil.copyfile(src / "fs.img", image)
    normal = src / "kernel/kernel"
    with Guest(arch, normal, image, case / "seed.txt", cpus=3) as guest:
        guest.wait_for(b"\n$ ")
        guest.shell("mkdir /mnt")
        mounted(guest)
        shell(guest, "ext2overwrite seed 0", "ext2overwrite: PASS")
    kernel = src / "kernel/kernel-overwrite" if observed else normal
    with Guest(arch, kernel, image, case / "write.txt", cpus=3) as guest:
        mounted(guest)
        lines = shell(guest, f"ext2overwrite write {mode}", "ext2overwrite: PASS")
        block = verify_route(lines, mode) if observed else "-"
    with Guest(arch, normal, image, case / "cold.txt", cpus=3) as guest:
        mounted(guest)
        shell(guest, f"ext2overwrite cold {mode}", "ext2overwrite: PASS")
    image.unlink()
    print(f"{arch} {case.name}: PASS, ext2 block {block}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    tree = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory(prefix="ext2-overwrite-") as tmp:
        with tarfile.open(fileobj=io.BytesIO(tree)) as archive:
            archive.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/ext2overwrite.c")
        shutil.copyfile(HERE.parent / "backend_route/vfsroute.c", src / "user/vfsroute.c")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "route.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-overwrite", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        trial(args.arch, src, out, mode=0, observed=False)
        for mode in (0, 1, 2):
            trial(args.arch, src, out, mode, observed=True)


if __name__ == "__main__":
    main()
