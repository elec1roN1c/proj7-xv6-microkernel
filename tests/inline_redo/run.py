"""Cut an overwrite at durable boundaries, then replay with an unmodified kernel."""
import argparse
import os
import select
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest, copy_disk
from service.audit_root_write import MAGIC, RECEIPT, require
from stream_write.audit import root_file

ROOT_SIZE = 2000 * 1024
REDO = 1024 + 128
ID = (1 << 32) + 1
# Home bytes at the cut, receipt state, inline redo present, expected after boot.
CASES = {
    "before":    (b"seedDATA", 0, False, b"seedDATA"),
    "published": (b"seedDATA", 1, True,  b"NEXTDATA"),
    "installed": (b"NEXTDATA", 1, True,  b"NEXTDATA"),
    "acked":     (b"NEXTDATA", 2, False, b"NEXTDATA"),
    "again":     (b"NEXTDATA", 1, True,  b"NEXTDATA"),
    "drain":     (b"LATEDATA", 1, False, b"LATEDATA"),
}


def build(arch, work, out):
    src = work / "src"
    shutil.copytree(HERE.parents[1] / "src", src)
    shutil.copyfile(HERE.parent / "file_block_handoff/joint.c", src / "user/joint.c")
    make = ["make", "-s", "-j4", "ARCH=" + arch, "UPROGS=user/_init user/_sh user/_joint"]
    redo = src / "kernel/fsredo.c"
    writer = src / "kernel/fswrite.c"
    publish = "  bwrite(bp); // publish receipt and redo"
    home = "  bwrite(data); // install overwrite"
    # A distinct full transaction replaces the same bytes after install but before ACK.
    # This forces the ordering that would expose an undrained stale inline record.
    returned = "  end_op();\n  return result;\n}\n\nstatic struct receipt_query"
    later = """  end_op();
  if(result == 4){
    begin_op_exclusive();
    struct buf *next = bread(ROOTDEV, (uint)target);
    memmove(next->data, "LATE", 4);
    log_write(next);
    brelse(next);
    end_op();
    CUT
  }
  return result;
}

static struct receipt_query"""
    variants = [("before", redo, publish, "  CUT\n" + publish),
                ("published", redo, publish, publish + "\n  CUT"),
                ("installed", redo, home, home + "\n  CUT"),
                ("drain", writer, returned, later)]
    with (out / "build.log").open("wb") as log:
        def run(*args):
            subprocess.run(make + list(args), cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)

        run("clean")
        run("kernel/kernel", "fs.img")
        shutil.copyfile(src / "kernel/kernel", work / "acked")
        for label, path, old, new in variants:
            body = path.read_text()
            require(body.count(old) == 1, (path, old))
            cut = 'printf("inline cut ' + label + r'\n"); for(;;) {}'
            path.write_text(body.replace(old, new.replace("CUT", cut)))
            run("-W", "kernel/fsredo.c", "-W", "kernel/fswrite.c", "kernel/kernel")
            shutil.copyfile(src / "kernel/kernel", work / label)
            path.write_text(body)


def corrupt(disk, fault):
    data = bytearray(disk)
    if fault == "wrong-block":
        # An allocated data block in range, owned by a different inode.
        struct.pack_into("<I", data, REDO + 4, root_file(disk, "joint")[2][0])
    else:
        struct.pack_into("<Q", data, REDO + 8, ID + 1)
    return data


PANIC = b"panic: invalid inline redo\n"
BOOT = b"\nxv6 kernel is booting\n\n"
STARTUP = {f"hart {n} starting\n".encode() for n in (1, 2)}
STARTUP |= {f"svc: {role}: {state}\n".encode() for role in ("svcblock", "svcconsole")
            for state in ("mapped", "ready")}
STARTUP |= {f"init: required {role} ready\n".encode()
            for role in ("svcblock", "svcconsole", "svcfs")}


def rejected(raw):
    """Every byte belongs to one direct panic or the ordered console drain."""
    if not raw.startswith(BOOT) or len(raw) > len(BOOT) + len(PANIC) + sum(map(len, STARTUP)):
        return False
    # A panic can interrupt a startup line, even in the middle of a word.
    # Keep both interpretations of ambiguous characters until one fails.
    states = {(0, b"", frozenset())}
    for byte in raw[len(BOOT):]:
        following = set()
        for pos, prefix, seen in states:
            if pos < len(PANIC) and PANIC[pos] == byte:
                following.add((pos + 1, prefix, seen))
            line = prefix + bytes([byte])
            if line in STARTUP and line not in seen:
                following.add((pos, b"", seen | {line}))
            elif any(s.startswith(line) and s not in seen for s in STARTUP):
                following.add((pos, line, seen))
        if not following:
            return False
        states = following
    return any(pos == len(PANIC) and not prefix for pos, prefix, _ in states)


def wait_rejection(guest):
    # Ordinary Guest.wait_for treats all panic lines as immediate failures.
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        ready, _, _ = select.select([guest.proc.stdout], [], [], 0.1)
        if not ready:
            if rejected(guest.output):
                return
            continue
        data = os.read(guest.proc.stdout.fileno(), 4096)
        require(data, "unexpected QEMU exit during recovery")
        guest.log.write(data)
        guest.output.extend(data)
        require(b"\n$ " not in guest.output and b"kerneltrap" not in guest.output and
                b"FAIL" not in guest.output, "unexpected boot after bad redo")
    raise RuntimeError(f"missing complete rejection, see {guest.serial}")


def run(arch, out, work):
    out.mkdir(parents=True)
    build(arch, work, out)
    disk = work / "disk.img"
    normal = work / "acked"

    def save(name):
        with disk.open("rb") as image:
            (out / (name + ".img")).write_bytes(image.read(ROOT_SIZE))

    for name in CASES:
        source = work / "published.img" if name == "again" else work / "src/fs.img"
        copy_disk(source, disk)
        key = "installed" if name == "again" else name
        with Guest(arch, work / key, disk, out / (name + ".log"), cpus=3) as guest:
            if name != "again":
                guest.wait_for(b"\n$ ")
                if name == "acked":
                    guest.shell("joint run 0")
                else:
                    guest.proc.stdin.write(b"joint run 0\n")
                    guest.proc.stdin.flush()
            if name != "acked":
                guest.wait_for(f"inline cut {key}\n".encode())
        save(name)
        if name == "published":
            copy_disk(disk, work / "published.img")
        with Guest(arch, normal, disk, out / (name + "-cold.log"), cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            guest.shell("joint cold " + CASES[name][3].decode())
        save(name + "-cold")

    for fault in ("wrong-block", "wrong-id"):
        copy_disk(work / "published.img", disk)
        with disk.open("r+b") as image:
            image.write(corrupt((out / "published.img").read_bytes(), fault))
        try:
            with Guest(arch, normal, disk, out / (fault + ".log"), cpus=3) as guest:
                wait_rejection(guest)
        finally:
            save(fault)


def audit(arch, out):
    def read(name):
        raw = (out / (name + ".img")).read_bytes()
        log = (out / (name + ".log")).read_text()
        require(len(raw) == ROOT_SIZE and log.startswith(f"qemu-system-{arch}64 "), name)
        return raw, log

    for name, (home, state, active, final) in CASES.items():
        disk, log = read(name)
        key = "installed" if name == "again" else name
        require(f"/{key} " in log.splitlines()[0] and "panic:" not in log and "FAIL" not in log, name)
        if name == "acked":
            require("joint write 4\n" in log and "joint alias DATA EOF" in log, name)
        else:
            require(f"inline cut {key}\n" in log and "joint write 4" not in log, name)
        ino, data, (block,) = root_file(disk, "jtdata")
        require(data == home, (name, data))
        receipt = (MAGIC, state, ID, ino, 0, 4, 4) if state else (0,) * 7
        require(RECEIPT.unpack_from(disk, 1024 + 64) == receipt, (name, "receipt"))
        record = struct.pack("<IIQ368s", 0x314f4452, block, ID, b"NEXT") if active else bytes(384)
        require(disk[REDO:REDO+384] == record, (name, "redo"))
        after, boot = read(name + "-cold")
        require("/acked " in boot.splitlines()[0] and "panic:" not in boot and
                f"joint cold {final.decode()} EOF\n" in boot and "FAIL" not in boot, name)
        expected = bytearray(disk)
        expected[REDO:REDO+384] = bytes(384)
        expected[block*1024:block*1024+8] = final
        require(after == expected, (name, "unexpected root partition change"))
        print(arch, name, home.decode(), "receipt", state, "redo", int(active), "cold", final.decode())
    original, _ = read("published")
    for fault in ("wrong-block", "wrong-id"):
        disk, log = read(fault)
        body = (out / (fault + ".log")).read_bytes().partition(b"\n")[2]
        require("/acked " in log.splitlines()[0] and rejected(body) and
                "\n$ " not in log and disk == corrupt(original, fault), fault)
        print(arch, fault, "rejected, root unchanged")
    print(arch, "inline redo PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run:
        with tempfile.TemporaryDirectory() as tmp:
            run(args.arch, args.out.resolve(), Path(tmp))
    audit(args.arch, args.out.resolve())
