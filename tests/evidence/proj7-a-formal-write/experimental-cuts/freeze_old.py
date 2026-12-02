"""Inspect cf1935d's private write experiment before the old server exits.

python3 freeze_old.py SOURCE_TREE POSTREBOOT_ORACLE.py ARCH NEW_OUTPUT
The supplied oracle is check_disks.py from A's 4b849e8 post-reboot evidence.
"""
import argparse
import csv
import difflib
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def require(ok, message):
    if not ok:
        raise ValueError(message)


def patch_guest(source):
    before = source.read_text()
    text = before
    mark = "static void\nserve("
    require(text.count(mark) == 1, "serve entry changed")
    text = text.replace(mark, r'''static void
park(const char *window, struct ipc_msg *m)
{
  printf("journal-cut: window=%s old=%d writer=%d op=%d id=%p off=%u len=%u PARKED\n",
         window, getpid(), m->sender, m->op, (void *)m->args[0],
         (uint)m->args[1], (uint)m->args[2]);
  for(;;)
    pause(1000);
}

''' + mark)
    for fault, mode, spaces in (("BEFORE_WRITE", "before", 6), ("AFTER_COMMIT", "commit", 6),
                                ("LOST_ACK", "ack", 8)):
        indent = " " * spaces
        guard = indent + f"if(!replacement && fault == {fault} && offset == 4)"
        original = guard + "\n" + indent + "  exit(0);"
        require(text.count(original) == 1, f"{mode}: expected original service exit")
        replacement = (guard + "{\n" + indent + f'  park("{mode}", &m);\n' +
                       indent + "  exit(0);\n" + indent + "}")
        text = text.replace(original, replacement)
    source.write_text(text)
    return "".join(difflib.unified_diff(before.splitlines(keepends=True), text.splitlines(keepends=True),
                                        fromfile="a/tests/journal/recovery.c", tofile="b/tests/journal/recovery.c"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("oracle", type=Path)
    p.add_argument("arch", choices=("riscv", "loongarch"))
    p.add_argument("output", type=Path)
    args = p.parse_args()
    src, out = args.source.resolve(), args.output.resolve()
    out.mkdir(parents=True)
    Guest = module(src/"tests/journal/run.py").Guest
    read_fixture = module(args.oracle.resolve()).read_fixture
    header = ("arch", "window", "old_pid", "writer_pid", "op", "request_id", "offset", "length", "data",
              *(f"slot{i}_{field}" for i in range(2) for field in ("id", "offset", "length", "result")))
    with tempfile.TemporaryDirectory(prefix="proj7-cut-") as tmp, (out/"disk.csv").open("w", newline="") as fp:
        checkout = Path(tmp)
        shutil.copytree(src/"src", checkout/"src", symlinks=True)
        shutil.copytree(src/"tests/journal", checkout/"tests/journal")
        (out/"parking.patch").write_text(patch_guest(checkout/"tests/journal/recovery.c"))
        with (out/"build.log").open("wb") as log:
            subprocess.run(["make", "-C", str(checkout/"src"), f"ARCH={args.arch}", "-j4",
                            "JOURNAL_RECOVERY_TEST=1", "kernel/kernel-journal-recovery", "fs-journal-recovery.img"],
                           check=True, stdout=log, stderr=subprocess.STDOUT)
        writer = csv.writer(fp, lineterminator="\n")
        writer.writerow(header)
        for mode in ("before", "commit", "ack"):
            case = out/mode
            case.mkdir()
            disk = case/"disk.img"
            shutil.copyfile(checkout/"src/fs-journal-recovery.img", disk)
            kernel = checkout/"src/kernel/kernel-journal-recovery"
            with Guest(args.arch, kernel, disk, case/"park.log", cpus=3) as guest:
                guest.wait_for(b"\n$ ")
                guest.proc.stdin.write(f"journalrecover run {mode}\n".encode())
                guest.proc.stdin.flush()
                guest.wait_for(b" PARKED")
            # The old server could not exit. No replacement or alias write could run.
            serial = (case/"park.log").read_text()
            matches = re.findall(r"journal-cut: window=(\w+) old=(\d+) writer=(\d+) op=(\d+) "
                                 r"id=(0x[0-9A-Fa-f]+) off=(\d+) len=(\d+) PARKED", serial)
            require(len(matches) == 1 and matches[0][0] == mode, f"{mode}: no unique cutoff")
            _, old, caller, op, rid, off, size = matches[0]
            old, caller, op, rid, off, size = map(lambda v: int(v, 0), (old, caller, op, rid, off, size))
            require(old > 0 and caller > 0 and old != caller and rid >> 32 and rid & 0xffffffff == 2 and
                    (off, size, op) == (4, 4, 0x4604 if mode == "ack" else 0x4602), "wrong parked request")
            with disk.open("rb") as f:
                data, a, b = read_fixture(f)
            first = (rid-1, 0, 4, 4) if mode == "before" else (rid, 4, 4, 4)
            require(data == (b"head" if mode == "before" else b"headtail") and
                    a == first and b == (0, 0, 0, 0), f"{mode}: disk {data!r}, receipts {a}, {b}")
            writer.writerow((args.arch, mode, old, caller, op, rid, off, size, data.decode(), *a, *b))
            print(f"{args.arch} {mode}: {data.decode()} old={old} sender={caller} id={rid} receipts={a},{b}")


if __name__ == "__main__":
    main()
