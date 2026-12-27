"""Run full-size IPC, proxy cancellation and real memory pressure in a clean guest."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def audit(out):
    arch, sha, mode = (out / "revision").read_text().split()
    for cpu in (1, 3, 8):
        raw = (out / f"cpu{cpu}.log").read_text()
        expected = [r"ipctest: user transfer 1024 bytes", r"ipctest: PASS", r"proxytest: PASS",
                    f"pressure {mode} PASS clients 8 bytes 1024 exhausted [1-9][0-9]*"]
        if (f"qemu-system-{arch}64 " not in raw or f" -smp {cpu} " not in raw or
                any(len(re.findall("^" + item + "$", raw, re.M)) != 2 for item in expected) or
                re.search(r"FAIL|panic:|kerneltrap", raw)):
            raise ValueError((out, cpu))
        print(sha[:7], arch, cpu, mode, "2 rounds PASS", flush=True)


def run(arch, revision, out, mode):
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   revision + "^{commit}"], text=True).strip()
    out.mkdir(parents=True)
    (out / "revision").write_text(f"{arch} {sha} {mode}\n")
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["tar", "-xf", "-", "-C", tmp],
                       input=subprocess.check_output(["git", "archive", sha, "src"]), check=True)
        src = Path(tmp) / "src"
        shutil.copyfile(HERE / "pressure.c", src / "user/pressure.c")
        programs = "UPROGS=user/_init user/_sh user/_ipctest user/_proxytest user/_pressure"
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", f"ARCH={arch}", programs, "kernel/kernel", "fs.img"],
                           cwd=src, check=True, stdout=log, stderr=subprocess.STDOUT)
        for cpu in (1, 3, 8):
            with Guest(arch, src/"kernel/kernel", src/"fs.img", out/f"cpu{cpu}.log", cpus=cpu) as g:
                g.wait_for(b"\n$ ")
                for _ in range(2):
                    for cmd in ("ipctest", "proxytest", "pressure " + mode):
                        if b"PASS" not in g.shell(cmd):
                            raise ValueError(g.serial)
    audit(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("revision")
    parser.add_argument("out", type=Path)
    parser.add_argument("--control", action="store_true")
    args = parser.parse_args()
    run(args.arch, args.revision, args.out.resolve(), "control" if args.control else "check")
