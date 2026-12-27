"""Exercise B's ext2 file service with the candidate or a test-only v1 sender."""
import argparse
import hashlib
import io
import os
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


def preview_sender(src):
    # Only in the temporary export of the old kernel. Never infer this mode
    # from a failed test, or substitute for A's production sender.
    path = src / "kernel/file.c"
    code = path.read_text()
    old = """    if(ip->fstype == FS_EXT2){
      uint block;
      if(ext2_file_read_block(ip, offset, &block) < 0)"""
    if code.count(old) != 1 or "SVC_FS_READ_EXT2_LOGICAL" in (src / "kernel/svc.h").read_text():
        raise ValueError("preview requires the pre-v1 kernel and header")
    path.write_text(code.replace(old, """    if(ip->fstype == FS_EXT2){
      msg.op = SVC_FS_READ_EXT2_LOGICAL;
      msg.args[3] = ip->dev;
    } else """ + old.lstrip()))


def fixture(src):
    data = bytearray(274438)
    data[:4] = b"HEAD"
    data[1021:1029] = b"abcdefgh"
    data[12285:12297] = b"DIRind01next"
    data[274429:] = b"LASTmore!"
    (src / "bmap.bin").write_bytes(data)
    subprocess.run(["debugfs", "-w", "-R", "write bmap.bin bmap.bin", "ext2.img"],
                   cwd=src, check=True)


def snapshot(src, out):
    # QEMU has stopped. Use the actual partition about to be cold-booted.
    with (src / "fs.img").open("rb") as disk:
        disk.seek(2000 * 1024)
        data = disk.read(4096 * 1024)
    volume = out / "ext2.img"
    volume.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    (out / "ext2.sha256").write_text(f"{digest}  ext2.img\n")
    return layout_from_disk(volume)


def layout_from_disk(volume):

    def debugfs(command):
        return subprocess.check_output(["debugfs", "-R", command, volume], text=True,
                                       env={**os.environ, "LC_ALL": "C"})

    stat = debugfs("stat /bmap.bin")
    imap = debugfs("imap /bmap.bin")
    ino = int(re.search(r"Inode: (\d+)", stat)[1])
    inode_block = int(re.search(r"located at block (\d+)", imap)[1])
    indirect = int(re.search(r"\(IND\):(\d+)", stat)[1])
    outer, inner = map(int, re.search(r"\(DIND\):(\d+), \(IND\):(\d+)", stat).groups())
    targets = {"double": [inode_block, outer, inner]}
    for index in (2, 11, 12, 13, 267, 268):
        targets[index] = int(debugfs(f"bmap /bmap.bin {index}"))
        if (targets[index] == 0) != (index in (2, 13)):
            raise ValueError(f"unexpected mapping for block {index}")
    return (ino, inode_block, indirect, targets), stat + imap


def check_retry(lines, layout):
    # Later shell commands can issue their own ext2 reads.
    lines = lines[:lines.index("mapread PASS")]
    disk_ino, inode_block, indirect, targets = layout
    app, ino, old = map(int, next(l for l in lines if l.startswith("mapread app ")).split()[2::2])
    new = int(next(l for l in lines if l.startswith("mapread DIRind01 ")).split()[-1])
    slices = [list(map(int, l.split()[1:])) for l in lines if l.startswith("slice ")]
    if ino != disk_ino or len(slices) != 4 or old == new:
        raise ValueError("missing or repeated slice, or no service change")
    tokens = [row[2] for row in slices]
    if len(set(tokens)) != 4 or min(tokens) < 1 << 63 or max(tokens) >= 1 << 64:
        raise ValueError("invalid kernel token or duplicate delivery")
    events = []
    for row, (pid, off, size) in zip(slices, [(old, 12285, 3), (old, 12288, 5),
                                             (new, 12288, 5), (new, 274429, 3)]):
        token = row[2]
        if row != [pid, app, token, ino, off, size, 2]:
            raise ValueError(f"unexpected slice {row}")
        events.append("slice " + " ".join(map(str, row)))
        blocks = [1, 2, inode_block]
        if off >= 12288:
            blocks.append(indirect)
        blocks.append(targets[off // 1024])
        events.extend(f"fetch {token} 2 {b}" for b in blocks)
        if token == tokens[1]:
            events.append(f"cut {token}")
    if [l for l in lines if l.startswith(("slice ", "fetch ", "cut "))] != events:
        raise ValueError("unexpected metadata, target block or interruption order")
    check_boundary(lines, app, ino, new, tokens, targets)


def check_boundary(lines, app, ino, fs, tokens, targets):
    # The 8-byte read starts in logical block 267. Its second slice and
    # the short read at EOF must use the mapped block from the same disk.
    last = tokens[-1]
    logical = f"audit recv {fs} {app} {last} 4 {ino} 274429 3 2"
    end = lines.index(f"fetch {last} 2 {targets[267]}")
    if lines[:end].count(logical) != 1 or any(l.startswith("audit map ") for l in lines[:end]):
        raise ValueError("expected a logical read through byte 274431")
    events = [l.split()[1:] for l in lines[end+1:] if l.startswith("audit ")]
    seen = set(tokens)
    tail = targets[268]
    for off, size in [(274432, 5), (274437, 1)]:
        if not events or events[0][0] != "recv" or len(events[0]) != 9:
            raise ValueError(f"missing logical request at {off}")
        token = int(events[0][3])
        if token in seen or not 1 << 63 <= token < 1 << 64:
            raise ValueError(f"invalid logical token at {off}")
        seen.add(token)
        if events.pop(0) != f"recv {fs} {app} {token} 4 {ino} {off} {size} 2".split():
            raise ValueError(f"wrong logical request at {off}")
        for b in [1, 2, *targets["double"], tail]:
            cold = events and events[0][0] == "io"
            if b == tail and bool(cold) != (off == 274432):
                raise ValueError(f"wrong data cache state at {off}")
            if cold:
                receipt, sender, driver, dev, block = map(int, events.pop(0)[1:])
                if ((receipt, sender, dev, block) != (token, fs, 2, b) or
                        driver <= 0 or driver in (app, fs)):
                    raise ValueError(f"wrong completion at {off}")
            if not events or events.pop(0) != f"fetch {token} 2 {b}".split():
                raise ValueError(f"wrong double-indirect fetch at {off}")
    if events:
        raise ValueError("unexpected activity after the short read")


def trial(src, out, arch):
    for mode, kernel in [("ordinary", "kernel"), ("cold", "kernel-map")]:
        log = out / f"{mode}.txt"
        if mode == "cold":
            layout, stat = snapshot(src, out)
            (out / "stat.txt").write_text(stat)
        with Guest(arch, src / "kernel" / kernel, src / "fs.img", log, cpus=3) as guest:
            guest.wait_for(b"\n$ ")
            if mode == "ordinary":
                guest.shell("mkdir /mnt")
            if b"mount: ext2 on /mnt dev 2\n" not in guest.shell("mount ext2 /mnt"):
                raise ValueError(f"mount failed, see {log}")
            command = "mapread" if mode == "ordinary" else "mapread retry"
            lines = guest.shell(command).decode().splitlines()
            if "mapread PASS" not in lines:
                raise ValueError(f"guest read failed, see {log}")
            if mode == "ordinary":
                guest.shell("cat /echo > /mnt/echo")
            else:
                check_retry(lines, layout)
            if b"\nELF_OK\n" not in guest.shell("/mnt/echo ELF_OK"):
                raise ValueError(f"mounted exec failed, see {log}")
            if b"unlinkopen: ok\n" not in guest.shell("unlinkopen /mnt/open.bin"):
                raise ValueError(f"unlinked file failed, see {log}")
            print(f"{arch} {mode} PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--preview", action="store_true", help="test-only v1 sender on pre-v1 kernel")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate], text=True).strip()
    mode = "preview" if args.preview else "candidate"
    print(sha, args.arch, mode, flush=True)
    (out / "revision.txt").write_text(f"{sha} {args.arch} {mode}\n")
    tree = subprocess.check_output([*git, "archive", sha, "src"])
    with tempfile.TemporaryDirectory(prefix="ext2-user-map-") as tmp:
        with tarfile.open(fileobj=io.BytesIO(tree)) as archive:
            archive.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/mapread.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={args.arch}"]
        if args.preview:
            preview_sender(src)
            make.append("CPPFLAGS=-DSVC_FS_READ_EXT2_LOGICAL=4")
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "ext2.img"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
            fixture(src)
            subprocess.run([*make, "kernel/kernel", "kernel/kernel-map", "fs.img"], cwd=src,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        trial(src, out, args.arch)


if __name__ == "__main__":
    main()
