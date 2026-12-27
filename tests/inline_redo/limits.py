"""Exercise overwrite boundaries and compare every byte after a cold restart."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

out = Path(sys.argv[1]).resolve()
out.mkdir(parents=True)
for arch in ("riscv", "loongarch"):
    with TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(HERE.parents[1] / "src", src)
        shutil.copyfile(HERE / "limits.c", src / "user/limits.c")
        with (out / (arch + "-build.txt")).open("wb") as log:
            make = ["make", "-s", "-j4", "ARCH=" + arch, "UPROGS=user/_init user/_sh user/_limits"]
            for targets in (["clean"], ["kernel/kernel", "fs.img"]):
                subprocess.run(make + targets, cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
        for stage in ("live", "cold"):
            path = out / f"{arch}-{stage}.txt"
            with Guest(arch, src / "kernel/kernel", src / "fs.img", path, cpus=3) as guest:
                guest.wait_for(b"\n$ ")
                reply = guest.shell("limits " + stage)
                if f"limits {stage} PASS\n".encode() not in reply or b"FAIL" in reply:
                    raise ValueError(path)
                print(arch, stage, "PASS")
