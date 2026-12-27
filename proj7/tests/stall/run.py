"""Inject user-mode spins into isolated service images, never into release builds."""
import argparse
import io
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest, copy_disk
from service.audit_root_write import require
from stream_write.audit import root_file


def inject(path, marker, before):
    text = path.read_text()
    require(text.count(marker) == 1, marker)
    path.write_text(text.replace(marker, before + marker))


def audit(out, page=False):
    _, arch, cpus = (out / "revision.txt").read_text().split()
    log = (out / "live.log").read_text()
    cold = (out / "cold.log").read_text()
    for text in (log, cold):
        require(f"qemu-system-{arch}64 " in text and f"-smp {cpus} " in text, out)
        require(not any(s in text for s in ("FAIL", "panic:", "kerneltrap", "stall waiting")), out)
    if page:
        require(re.findall(r"^stall page refusal (\d+) size (\d+)$", log, re.M) ==
                [(str(i), "12288") for i in range(3)] and log.count("stall page 0 PASS") == 1 and
                cold.count("stall page 1 PASS") == 1, out)
        beats = re.findall(r"^stall heartbeat 4 (\d+) (\d+) (\d+)$", log, re.M)
        require(len(beats) == 2 and beats[0][1] == beats[1][0] and
                all(int(b) > int(a) > 0 and 0 < int(n) <= 20 for a, b, n in beats), beats)
        root = (out / "live.xv6").read_bytes()
        ino, data, _ = root_file(root, "pages")
        require(data == b"".join(struct.pack("<I", 0x67500000+i) for i in range(4096))
                and root == (out / "cold.xv6").read_bytes(), out)
        magic, state, req, target, off, n, result = struct.unpack_from("<IIQIIIi", root, 1024+64)
        require((magic, state, target, off, n, result) == (0x31525746, 2, ino, 12288, 4096, 4096)
                and req >> 32 and req & 0xffffffff == 15, "page receipt")
        print("stall page PASS", out.name, beats, "ACK", req, flush=True)
        return
    require(log.count("stall block PASS") == log.count("stall before refused size 4") ==
            cold.count("stall cold PASS") == 1, out)
    heartbeats = re.findall(r"^stall heartbeat (\d+) (\d+) (\d+) (\d+)$", log, re.M)
    require([h[0] for h in heartbeats] == ["3", "4", "4"] and
            all(int(h[2]) > int(h[1]) > 0 and 0 < int(h[3]) <= 20 for h in heartbeats) and
            heartbeats[1][2] == heartbeats[2][1], heartbeats)
    match, = re.findall(r"^stall after committed size 8 inode (\d+) PASS$", log, re.M)
    root = (out / "live.xv6").read_bytes()
    ino, data, _ = root_file(root, "stalled")
    require(ino == int(match) and data == b"headtail" and root == (out / "cold.xv6").read_bytes(), out)
    magic, state, req, target, off, n, result = struct.unpack_from("<IIQIIIi", root, 1024 + 64)
    require((magic, state, target, off, n, result) == (0x31525746, 2, ino, 4, 4, 4) and
            req >> 32 and req & 0xffffffff == 2, "last committed receipt")
    print("stall PASS", out.name, heartbeats, "ACK", req, "headtail", flush=True)


def run(arch, rev, out, cpus, control, page=False):
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   rev + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {arch} {cpus}\n")
    with tempfile.TemporaryDirectory() as tmp:
        data = subprocess.check_output(["git", "archive", sha, "src"])
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/stall.c")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(HERE / "test.mk"), f"ARCH={arch}"]
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "kernel/kernel", "fs.img"], cwd=src, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
            normal = Path(tmp) / "normal"
            shutil.copyfile(src / "kernel/kernel", normal)
            inject(src / "user/svcblock.c", "  if(m->op == SVC_BLOCK_PROBE){", """
  if(m->op == SVC_BLOCK_PROBE && m->args[0] == 0x5151)
    for(;;) asm volatile("nop");
""")
            fs = src / "user/svcfs.c"
            inject(fs, "      int result = request.op == SVC_FILE_STATUS", """
      if(request.op == SVC_FILE_WRITE && request.args[1] == 4 && request.args[2] == 3)
        for(;;) asm volatile("nop");
""")
            inject(fs, "    ipc_reply(&request);", """
    if(request.op == SVC_FILE_WRITE && request.args[1] == 4 && request.args[2] == 4 &&
       request.args[3] == 4)
      for(;;) asm volatile("nop");
""")
            if page:
                inject(fs, "      int result = request.op == SVC_FILE_STATUS", """
      if(request.op == SVC_FILE_WRITE && request.args[1] == 12288 && request.args[2] == 4096){
        uint first = request.args[3];
        uint id = request.args[0];
        if(id == 12)
          request.args[3] = first | ((uint64)(first + 3) << 32);
        if(id == 13)
          request.args[3] = (request.args[3] & ~0xffffffffUL) | (FSSIZE - 2);
        if(id == 14)
          for(;;) asm volatile("nop");
      }
""")
                inject(fs, "    ipc_reply(&request);", """
    if(request.op == SVC_FILE_WRITE && (uint)request.args[0] == 15 &&
       request.args[1] == 12288 && request.args[2] == 4096 && request.args[3] == 4096)
      for(;;) asm volatile("nop");
""")
            subprocess.run([*make, "kernel/kernel"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        fault = src / "kernel/kernel"
        require(normal.read_bytes() != fault.read_bytes(), "test images not linked")
        disk = src / "fs.img"
        if control:
            for mode, role in (("all", 3), ("before", 4), ("after", 4)):
                image = Path(tmp) / "trial.img"
                copy_disk(disk, image)
                with Guest(arch, fault, image, out / f"{mode}.log", cpus=cpus) as g:
                    g.wait_for(b"\n$ ")
                    g.proc.stdin.write(f"stall {mode}\n".encode())
                    g.proc.stdin.flush()
                    marker = f"stall waiting {role} ".encode()
                    g.wait_for(marker)
                    g.wait_for(b"\n", g.output.index(marker))
                    require(b"FAIL" not in g.output, g.serial)
                    print(arch, mode, "control still waiting after 20 ticks", flush=True)
            return
        for stage, kernel, mode in (("live", fault, "page" if page else "all"),
                                    ("cold", normal, "pagecold" if page else "cold")):
            with Guest(arch, kernel, disk, out / f"{stage}.log", cpus=cpus) as g:
                g.wait_for(b"\n$ ")
                require(b"PASS\n$ " in g.shell(f"stall {mode}"), g.serial)
            with disk.open("rb") as f:
                (out / f"{stage}.xv6").write_bytes(f.read(2000*1024))
        audit(out, page)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=("riscv", "loongarch"))
    ap.add_argument("revision")
    ap.add_argument("out", type=Path)
    ap.add_argument("--cpus", type=int, default=3)
    variant = ap.add_mutually_exclusive_group()
    variant.add_argument("--control", action="store_true")
    variant.add_argument("--page", action="store_true")
    args = ap.parse_args()
    run(args.arch, args.revision, args.out.resolve(), args.cpus, args.control, args.page)
