"""Did an overwrite commit if the old and new bytes are identical?"""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from run_fs_write import HERE, check_extra_window, check_guest_result, exercise
from fs_write_trace import WRITE, check_service_status, check_trace, one, parse, require
from service.audit_root_write import BLOCK, MAGIC, check_disk


def run(arch, out):
    out.mkdir(parents=True)
    with TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(HERE.parents[1] / "src", src)
        make = ["make", "-C", src, "-f", "Makefile", "-f", HERE / "fswrite.mk", "ARCH=" + arch,
                "--eval=user/fswcheck.o: private CFLAGS += -DFSW_SAME_WRITE"]
        with (out / "build.log").open("wb") as log:
            for targets in [["clean"], ["-j4", "kernel/kernel", "kernel/kernel-fswtrace",
                                          "kernel/kernel-fswbefore", "fs.img"]]:
                subprocess.run(make + targets, stdout=log, stderr=subprocess.STDOUT, check=True)
        for window, suffix in (("before", "before"), ("commit", "trace")):
            case = out / window
            exercise(arch, src / ("kernel/kernel-fsw" + suffix), src / "kernel/kernel",
                     src / "fs.img", case, "at-write", before=window == "before")
            # Only the first 2000 KiB (xv6) are part of this experiment.
            for name in ("at-window.img", "disk.img"):
                with (case / name).open("r+b") as disk:
                    disk.truncate(2000 * BLOCK)
            (case / "window-reboot.img").unlink()


def audit(arch, case):
    before = case.name == "before"
    suffix = "-before" if before else ""
    result, offset = (-1, 4) if before else (4, 8)
    for name, stage in (("at-write", "at-write"), ("check", "check" + suffix), ("run", "run" + suffix)):
        path = case / (name + ".log")
        output = check_guest_result(path.read_bytes(), stage, path)
        command = output.splitlines()[0]
        kernel = ("kernel-fswbefore" if before else "kernel-fswtrace") if name == "run" else "kernel"
        require(f"qemu-system-{'riscv64' if arch == 'riscv' else 'loongarch64'} " in command and
                f"/kernel/{kernel} " in command, f"unexpected image in {path}")
    require(output.count("fswcheck: initial=headtail") == 1, "missing initial readback")
    if before:
        check_extra_window(output, True)
    else:
        require(check_trace(output), "missing overwrite")
    check_service_status(output, result)
    events, begin, end = parse(output, result)
    inode = begin.fields["ino"]
    rid = one([e for e in events if e.matches("recv", op=WRITE, off=4, len=4)], "overwrite").fields["id"]
    alias = one([e for e in events if e.matches("recv", op=WRITE, off=offset, len=1)], "alias").fields["id"]
    print(arch, case.name, f"svcfs={begin.fields['fs']}->{end.fields['fs']} id={rid} ret={result} off={offset}")
    receipt = (0,) * 7 if before else (MAGIC, 1, rid, inode, 4, 4, 4)
    check_disk(case / "at-window.img", inode, b"headtail", receipt)
    check_disk(case / "disk.img", inode, b"head!ail" if before else b"headtail!",
               (MAGIC, 2, alias, inode, offset, 1, 1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--run", action="store_true", help="build and run before auditing")
    args = parser.parse_args()
    root = HERE.parents[1]
    if args.run and (root / "VERSION").exists():
        with TemporaryDirectory() as tmp:
            subprocess.run(["bash", root / "tests/release/check_export.sh", Path(tmp) / "check.git"],
                           cwd=root, check=True)
    for arch in ("riscv", "loongarch"):
        out = args.folder.resolve() / arch
        if args.run:
            run(arch, out)
        for window in ("before", "commit"):
            audit(arch, out / window)
    print("Same-byte overwrite: four windows PASS")
