"""Compare every byte of the replacement's read with the pristine image and check reset order."""

import argparse
import hashlib
import io
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output(
        [*git, "rev-parse", "--verify", args.candidate + "^{commit}"], text=True
    ).strip()
    with tempfile.TemporaryDirectory(prefix="block-handoff-") as tmp:
        work = Path(tmp)
        with tarfile.open(
            fileobj=io.BytesIO(subprocess.check_output([*git, "archive", sha, "src"]))
        ) as t:
            t.extractall(work, filter="data")
        subprocess.run(["git", "apply", str(HERE / "read-probe.patch")], cwd=work, check=True)
        src = work / "src"
        with (out / "build.log").open("wb") as log:
            subprocess.run(
                ["make", "-j4", "ARCH=" + args.arch, "kernel/kernel", "fs.img"],
                cwd=src,
                stdout=log,
                stderr=log,
                check=True,
            )
        disk = src / "fs.img"
        with disk.open("rb") as f:
            f.seek(1024)
            expected = f.read(1024)
        with Guest(args.arch, src / "kernel/kernel", disk, out / "read.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            lines = g.shell("blkinflight read").decode().splitlines()
        if "block-read PASS" not in lines:
            raise ValueError("guest did not verify all replacement reads")
        print(sha, args.arch, "ROOTDEV block 1 SHA-256", hashlib.sha256(expected).hexdigest())
        previous = 0
        for point, cut in enumerate(("pre-publish", "post-kick", "used-ok"), 1):
            returned = bytes.fromhex(
                "".join(s.split()[-1] for s in lines if s.startswith(f"block-reference {point} "))
            )
            if returned != expected:
                raise ValueError("source block differs from pristine image")
            start = lines.index("svc: block-cut " + cut, previous)
            end = next(
                i
                for i in range(start + 1, len(lines))
                if lines[i].startswith(f"blkinflight: read point={point} ")
            )
            event = re.fullmatch(
                r"blkinflight: read point=\d+ old=(\d+) new=(\d+) magic=0x10203040", lines[end]
            )
            old, new = map(int, event.groups())
            reset = lines.index(f"block-reset old={old} status=0", start, end)
            mapped = lines.index("svc: svcblock: mapped", reset, end)
            lines.index("svc: svcblock: ready", mapped, end)
            if old == new:
                raise ValueError("missing generation change")
            print(cut, old, "->", new, "reset=0 before map and ready; full 1024 bytes PASS")
            previous = end


if __name__ == "__main__":
    main()
