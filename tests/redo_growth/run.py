"""Stop the first indirect extension between redo, header and home writes."""
import argparse
import io
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from baseline_compare.run import boot, counters, request, require
from file_block_handoff.run import snapshot
from audit import audit


def instrument(path):
    text = path.read_text()
    page = "block_write_redo(log.dev, log.start + first + 1, redo, count);"
    stages = [("write_log();", "staged"), ("write_head();    // Write header to disk -- the real commit", "header"),
              ("install_trans(0); // Now install writes to home locations", "home")]
    if page in text:
        stages.insert(0, (page, "page"))
    for marker, label in stages:
        require(text.count(marker) == 1, marker)
        guard = "if(count == 4) " if label == "page" else ""
        text = text.replace(marker, marker + f'\n    {guard}stop_growth("{label}");')
    marker = "static void\nwrite_log(void)\n{"
    require(text.count(marker) == 1, marker)
    text = text.replace(marker, r'''static void
stop_growth(char *step)
{
  if(log.lh.n != 5 || log.lh.block[4] != 1)
    return;
  extern int consoleread(int, uint64, int);
  char c[2];
  printf("growth cut %s\n", step);
  if(consoleread(0, (uint64)c, 2) != 2 || c[0] != 'g' || c[1] != '\n')
    panic("growth command");
}

static void
write_log(void)
{
  stop_growth("before");''')
    path.write_text(text)
    return ["before"] + [s for _, s in stages]


def capture(arch, src, out, stages):
    disk, sock = src / "fs.img", src / "qmp"
    raw = {}
    with boot(arch, src/"kernel/kernel", disk, out/"live.log", True, qmp=sock) as g:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect(str(sock))
            with client.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), sock)
                request(stream, "qmp_capabilities")
                pos = len(g.output)
                g.proc.stdin.write(b"redo grow\n")
                g.proc.stdin.flush()
                for stage in stages:
                    g.wait_for(f"growth cut {stage}\n".encode(), pos)
                    pos = len(g.output)
                    raw[stage] = counters(stream)
                    image = src / f"{stage}.img"
                    snapshot(g, disk, image)
                    with image.open("rb") as f:
                        (out / f"{stage}.xv6").write_bytes(f.read(2000 * 1024))
                    g.proc.stdin.write(b"g\n")
                    g.proc.stdin.flush()
                g.wait_for(b"redo 13 blocks PASS\n$ ", pos)
                raw["done"] = counters(stream)
    (out / "counters.json").write_text(json.dumps(raw, indent=2) + "\n")
    with disk.open("rb") as f:
        (out / "done.xv6").write_bytes(f.read(2000 * 1024))
    for stage in stages:
        image = src / f"{stage}.img"
        blocks = 13 if stage in ("header", "home") else 12
        with boot(arch, src/"normal", image, out/f"{stage}.log", True) as g:
            require(f"redo {blocks} blocks PASS\n$ ".encode() in g.shell(f"redo {blocks}"), g.serial)
        with image.open("rb") as f:
            (out / f"{stage}-cold.xv6").write_bytes(f.read(2000 * 1024))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=("riscv", "loongarch"))
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    args = ap.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    (out / "revision.txt").write_text(f"{sha} {args.arch}\n")
    with tempfile.TemporaryDirectory() as tmp:
        tree = subprocess.check_output(["git", "archive", sha, "src"])
        with tarfile.open(fileobj=io.BytesIO(tree)) as archive:
            archive.extractall(tmp, filter="data")
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "guest.c", src / "user/redo.c")
        make = ["make", "-j4", f"ARCH={args.arch}", "UPROGS=user/_init user/_sh user/_redo"]
        with (out / "build.log").open("wb") as log:
            subprocess.run([*make, "kernel/kernel", "fs.img"], cwd=src, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
            shutil.copyfile(src / "kernel/kernel", src / "normal")
            stages = instrument(src / "kernel/log.c")
            subprocess.run([*make, "kernel/kernel"], cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        capture(args.arch, src, out, stages)
        audit(out)


if __name__ == "__main__":
    main()
