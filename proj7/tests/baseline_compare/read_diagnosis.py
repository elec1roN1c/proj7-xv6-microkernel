"""LoongArch read controls: duplicate build and a 12-byte text placement change."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from layout_probe import ORDER
from run import BEFORE_ACK, BEFORE_GATE, build, digest, require, sample

TOOLS = "loongarch64-linux-gnu-"


def investigate(out):
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, sha = build("loongarch", work, out, BEFORE_GATE, BEFORE_ACK)
        del kernels["buaa"]
        symbols = {}
        hashes = {}
        for name in ("team", "candidate", "repeat", "placed"):
            if name in ("placed", "repeat"):
                src = work / name / "src"
                shutil.copytree(work / ("team" if name == "placed" else "candidate") / "src", src)
                if name == "placed":
                    with (src / "kernel/fswrite.c").open("a") as code:
                        code.write('\nasm(".pushsection .text.endpad, \\"ax\\"\\n.space 12\\n.popsection");\n')
                with (out / f"{name}.build.log").open("wb") as log:
                    subprocess.run(["make", "-B", "-j4", "ARCH=loongarch", "kernel/kernel"], cwd=src,
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
                kernels[name] = src / "kernel/kernel"
            kernel = kernels[name]
            flat = work / f"{name}.bin"
            subprocess.run([TOOLS+"objcopy", "-O", "binary", kernel, flat], check=True)
            hashes[name] = digest(flat)
            nm = subprocess.check_output([TOOLS+"nm", "-n", kernel], text=True)
            symbols[name] = {s[2]: s[0] for s in map(str.split, nm.splitlines())
                             if len(s) == 3 and s[2] in ("sys_read", "fileread", "root_io_leave",
                                "sys_ipc_recv", "memmove", "sys_fs_read_block", "end")}
        (out / "layout.json").write_text(json.dumps(dict(flat=hashes, symbols=symbols), indent=2)+"\n")
        require(hashes["candidate"] == hashes["repeat"], hashes)
        require(symbols["placed"]["sys_read"] == symbols["candidate"]["sys_read"], symbols)
        writer = None
        for rnd, order in enumerate(ORDER * 2, 1):
            for slot, i in enumerate(order, 1):
                name = list(kernels)[i]
                log = out / f"{rnd}-{name}.log"
                row, = sample("loongarch", name, kernels[name], image, sha, work, log, [("hot", 512, 1)])
                row.update(round=rnd, slot=slot, variant=name, image=sha, log=log.name)
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                f.flush()


if __name__ == "__main__":
    investigate(Path(sys.argv[1]).resolve())
