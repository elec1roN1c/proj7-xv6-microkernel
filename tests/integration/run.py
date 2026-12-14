"""Run one architecture against one immutable production tree in the local repo."""
import argparse
import csv
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def run(script, *args):
    subprocess.run([sys.executable, script, *args], cwd=ROOT, check=True)


def root_windows(arch, sha, out):
    run("tests/integration/run_fs_write.py", arch, out, "--candidate", sha, "--extra-windows")
    for folder, mode in [("before", "before"), ("observed", "commit"), ("ack", "ack")]:
        run("tests/service/audit_root_write.py", out / folder, mode)
        print(f"{arch} root {mode}: disk and receipt PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("output", type=Path)
    parser.add_argument("--ack", action="store_true", help="include single-write ACK boundary tests")
    parser.add_argument("--two-writers", action="store_true", help="include queued root writers and service exits")
    args = parser.parse_args()
    arch, out = args.arch, args.output.resolve()
    git = ["git", "rev-parse", "--verify", "--end-of-options"]
    sha = subprocess.check_output([*git, args.candidate + "^{commit}"],
                                  cwd=ROOT, text=True).strip()
    out.mkdir(parents=True)
    (out / "revision.txt").write_text(f"{arch} {sha}\n")
    print(arch, sha, flush=True)
    root_windows(arch, sha, out / "root")
    if args.two_writers:
        run("tests/integration/run_two_writers.py", arch, sha, out / "writers")
    run("tests/backend_route/run.py", sha, out / "files", "--arch", arch)
    for backend in ("ext2", "fat32"):
        run(f"tests/service/check_{backend}_read_route.py", out / "files")
    run("tests/exec_route/run.py", arch, sha, out / "exec")
    run("tests/ext2_overwrite/run.py", arch, sha, out / "ext2")
    run("tests/file_block_handoff/run.py", arch, sha, out / "block", *(["--ack"] if args.ack else []))

    with (out / "files/routes.csv").open() as table:
        rows = list(csv.DictReader(table))
    for row in rows:
        if row["phase"] in ("create", "first-write", "overwrite") and not row["fs_received"]:
            print(f"NO FS RECEIPT: {row['backend']} {row['phase']}")
    print(f"{arch} integration checks PASS. See files/routes.csv for service coverage.")


if __name__ == "__main__":
    main()
