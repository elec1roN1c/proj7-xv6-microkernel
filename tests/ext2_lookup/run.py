"""Verify xv6, ext2 and FAT32 directory selection and explicit confirmation of a missing link name."""
import argparse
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


def fixture(src):
    (src / "alias").write_bytes(b"A")
    (src / "exact").write_bytes(b"E")
    commands = ["write alias abcdefghijklmn-more", "write alias longalias12345-extra"]
    # Put the exact 14-byte match after the alias and a directory block boundary.
    commands += [f"write alias filler-{i}-" + "q" * 180 for i in range(10)]
    commands += ["write exact abcdefghijklmn", "mkdir sub", "write alias sub/target"]
    subprocess.run(["debugfs", "-w", "-f", "-", "ext2.img"], check=True, cwd=src,
                   input="\n".join(commands) + "\n", text=True, stdout=subprocess.DEVNULL)


def audit_confirm(lines):
    rows = [tuple(map(int, s.split()[2:])) for s in lines if s.startswith("confirm reply ")]
    if ("confirm PASS" not in lines or len(rows) != 30 or len({r[4] for r in rows}) != 30 or
            len({r[2] for r in rows}) != 1):
        raise ValueError("incomplete name check or reused IPC token")
    prior = rows[0][3]
    for dev in (1, 2, 3):
        group, rows = rows[:10], rows[10:]
        new, hit = group[-1][3], group[-1][6]
        if prior == new or not 0 < hit < (1 << 64)-1:
            raise ValueError("missing replacement or existing name")
        for i, (vol, n, app, fs, token, reads, result) in enumerate(group, 1):
            if ((vol, n, fs) != (dev, i, prior if i <= 6 else new) or app == fs or
                    reads < 1 or not 1 << 63 <= token < 1 << 64 or
                    result != ((1 << 64)-1 if i <= 7 else hit)):
                raise ValueError(f"bad confirmation {dev}/{i}")
        prior = new
    print("confirm PASS: 21 malformed replies refused and 3 service replacements", flush=True)


def audit_walk(lines):
    if "walk PASS" not in lines or any("lookup denied" in line for line in lines):
        raise ValueError("path walk failed")
    replies = [tuple(map(int, line.split()[2:])) for line in lines if line.startswith("walk reply ")]
    expected = []
    for path in ([8, 8], [8, 6, 6], [8, 7, 7]):
        expected.extend((15, 513, op) for op in path[:-1])  # create parent
        for mode in (2, 1, 1025):  # read-write, write-only, truncate
            expected.extend((15, mode, op) for op in path)
        expected.extend((18, -1, op) for op in path[:-1])  # unlink parent
    # mkdir, chdir, link (source and destination), mknod, exec.
    for call, count in [(20, 1), (9, 2), (19, 4), (17, 2), (7, 1)]:
        expected.extend([(call, -1, 8)] * count)
    if [r[:3] for r in replies] != expected or len({r[3:] for r in replies}) != 1:
        raise ValueError(f"wrong path or actor sequence: {replies}")
    app, service = replies[0][3:]
    if min(app, service) <= 0 or app == service:
        raise ValueError("invalid path actors")
    # The final hard-link name is a mutation, after the four ordinary
    # components. Require the service's slot before one locked recheck.
    trace = [line for line in lines if line.startswith("walk ")]
    pos = len(expected) - 3
    if (len(trace) != len(expected) + 3 or trace[-1] != "walk PASS" or
            trace[pos:pos+2] != [f"walk slot {app} {service} 32", f"walk recheck {app}"]):
        raise ValueError("wrong hard-link proposal or duplicate-name check")
    print(f"walk PASS: {len(replies)} replies, PID {app} -> {service}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=["riscv", "loongarch"])
    parser.add_argument("sha")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.sha + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    with tempfile.TemporaryDirectory() as tmp:
        tree = subprocess.check_output(["git", "archive", sha, "src"])
        with tarfile.open(fileobj=io.BytesIO(tree)) as t:
            t.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/lookup.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={args.arch}"]
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "ext2.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            fixture(src)
            subprocess.run([*make, "kernel/kernel", "kernel/kernel-lookup", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        shutil.copyfile(src / "ext2.img", out / "fixture.ext2")
        for name in ("kernel", "kernel-lookup"):
            log = out / f"{name}.log"
            with Guest(args.arch, src / "kernel" / name, src / "fs.img", log, cpus=3) as g:
                g.wait_for(b"\n$ ")
                lines = g.shell("lookup root" if name == "kernel" else "lookup root fault").decode().splitlines()
                if "rootlookup PASS" not in lines or any("lookup denied" in l for l in lines):
                    raise ValueError(f"xv6 lookup failed: {log}")
                if name == "kernel":
                    g.shell("mkdir /mnt")
                if b"mount: ext2 on /mnt dev 2" not in g.shell("mount ext2 /mnt"):
                    raise ValueError("mount failed")
                lines = g.shell("lookup" if name == "kernel" else "lookup fault").decode().splitlines()
                if "lookup PASS" not in lines or any("lookup denied" in l for l in lines):
                    raise ValueError(f"lookup failed: {log}")
                if name == "kernel-lookup":
                    replies = [tuple(map(int, l.split()[2:])) for l in lines if l.startswith("lookup reply ")]
                    first, retry = replies[:2]
                    if (len(replies) < 13 or first[1] == retry[1] or first[3:] != retry[3:] or
                            len({r[2] for r in replies}) != len(replies) or
                            any(not 1 << 63 <= r[2] < 1 << 64 for r in replies)):
                        raise ValueError("missing restart or duplicate lookup")
                if name == "kernel":
                    g.shell("mkdir /fat")
                if b"mount: fat32 on /fat dev 3" not in g.shell("mount fat32 /fat"):
                    raise ValueError("FAT32 mount failed")
                lines = g.shell("lookup fat" if name == "kernel" else "lookup fat fault").decode().splitlines()
                if "fatlookup PASS" not in lines or any("lookup denied" in l for l in lines):
                    raise ValueError(f"FAT32 lookup failed: {log}")
                if name == "kernel":
                    if b"invalidate PASS" not in g.shell("lookup invalidate"):
                        raise ValueError(f"stale lookup after recreation: {log}")
                else:
                    for label in ("rootlookup", "lookup", "fatlookup"):
                        counts = [int(l.split()[-1]) for l in g.output.decode().splitlines()
                                  if l.startswith(label + " fetch ")]
                        if len(counts) != 6 or min(counts[:2]) <= 0 or any(counts[2:]):
                            raise ValueError(f"expected cold restart then four hits: {label} {counts}")
                listing = g.shell("lookup listing" if name == "kernel" else "lookup listing fault")
                if b"listing PASS" not in listing:
                    raise ValueError(f"directory enumeration failed: {log}")
                if name == "kernel-lookup":
                    audit_confirm(g.shell("lookup confirm").decode().splitlines())
                    audit_walk(g.shell("lookup walk").decode().splitlines())
                print(args.arch, name, "xv6+ext2+fat32 lookup PASS", flush=True)
            if name == "kernel":
                with (src / "fs.img").open("rb") as image:
                    (out / "fixture.xv6").write_bytes(image.read(2000 * 1024))
                snapshot_fat(src / "fs.img", out / "fixture.fat.gz")


if __name__ == "__main__":
    main()
