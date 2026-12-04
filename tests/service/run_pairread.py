"""Check two ordinary readers across the same registered filesystem service exit."""

import argparse
import io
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
from fs_write_trace import one, parse_event, require


def check_pair(output, observed):
    lines = output.splitlines()
    require(lines.count("pairread: PASS") == 1 and "pairread: FAIL" not in output,
            "both readers must finish successfully")
    rows = re.findall(r"^pairread: verified pid=(\d+) ino=(\d+) head=(\w+) tail=(\w+) eof=0$", output, re.M)
    require(len(rows) == 2 and {(r[2], r[3]) for r in rows} == {("A123", "a456"), ("B123", "b456")},
            "wrong client contents or EOF")
    clients = {int(pid): int(ino) for pid, ino, _, _ in rows}
    require(len(clients) == len(set(clients.values())) == 2 and min(*clients, *clients.values()) > 0,
            "client PIDs and fixture inodes must be distinct")
    events = [parse_event(line, i) for i, line in enumerate(lines) if line.startswith("pairtrace:")]
    if not observed:
        require(not events, "ordinary kernel emitted observation events")
        return

    restart = one([e for e in events if e.kind == "restart"], "supervisor restart")
    traffic = [e for e in events if e.kind != "restart"]
    require([e.kind for e in traffic[:4]] == ["recv", "delivered", "queued", "cut"],
            "old service must have one delivered read and a second queued at exit")
    received, delivered, queued, cut = traffic[:4]
    require(received.fields == delivered.fields == cut.fields and restart.line > cut.line,
            "cut does not match original delivery or supervisor approval")
    old = delivered.fields["fs"]
    require({delivered.fields["app"], queued.fields["app"]} == set(clients), "wrong readers at cut")
    for e in (delivered, queued):
        require(e.matches(e.kind, fs=old, ino=clients[e.fields["app"]], off=0, len=4),
                "queued/delivered request does not match fixture")
    recovery = traffic[4:]
    require(len(recovery) == 8, "expected four recovered reads with matching replies")
    new = recovery[0].fields["fs"]
    supervisor = restart.fields["supervisor"]
    require(restart.fields["role"] == 4 and min(old, new, supervisor) > 0 and
            len({old, new, supervisor, *clients}) == 5, "invalid service replacement")
    for pid, inode in clients.items():
        actual = [e for e in recovery if e.fields.get("app") == pid]
        expected = [("recv", 0), ("reply", 0), ("recv", 4), ("reply", 4)]
        require(len(actual) == len(expected) and
                all(e.matches(kind, fs=new, ino=inode, off=off, len=4)
                    for e, (kind, off) in zip(actual, expected)),
                f"unexpected reply identity or shared offset for pid {pid}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path, help="new directory for build and serial logs")
    parser.add_argument("--candidate", default="cf1935d774f7d2b80e30cf81960e8150ac46f8be")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    repo = HERE.parents[1]
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=repo, text=True).strip()
    (out / "candidate.txt").write_text(sha + "\n")
    with tempfile.TemporaryDirectory(prefix="proj7-pairread-") as tmp:
        src = Path(tmp) / "src"
        archive = subprocess.check_output(["git", "archive", sha, "src"], cwd=repo)
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(tmp, filter="data")
        with (out / "build.log").open("wb") as log:
            subprocess.run(["make", "-j4", "-f", "Makefile", "-f", str(HERE / "pairread.mk"),
                            f"ARCH={args.arch}", "kernel/kernel", "kernel/kernel-pairread", "fs.img"],
                           cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
        for label in ("ordinary", "fault-1", "fault-2", "fault-3"):
            observed = label != "ordinary"
            kernel = src / "kernel" / ("kernel-pairread" if observed else "kernel")
            disk = Path(tmp) / "trial.img"
            shutil.copyfile(src / "fs.img", disk)
            serial = out / (label + ".txt")
            with Guest(args.arch, kernel, disk, serial, cpus=3) as guest:
                guest.wait_for(b"\n$ ")
                command = "pairread reverse" if label == "fault-2" else "pairread"
                check_pair(guest.shell(command).decode(), observed)
            print(f"{args.arch} {label} PASS", flush=True)


if __name__ == "__main__":
    main()
