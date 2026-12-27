"""Run one architecture against one immutable production tree in the local repo."""
import argparse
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
    ipc = subprocess.check_output(["git", "show", sha + ":src/kernel/ipc.c"], cwd=ROOT)
    if b"ipc_slot(" in ipc:
        run("tests/ipc/pressure.py", arch, sha, out / "pressure")
    root_windows(arch, sha, out / "root")
    if args.two_writers:
        run("tests/integration/run_two_writers.py", arch, sha, out / "writers")
    run("tests/ext2_lookup/run.py", arch, sha, out / "lookup")
    run("tests/ext2_lookup/audit.py", out / "lookup")
    run("tests/ext2_read_contract/run.py", arch, sha, out / "contract")
    run("tests/ext2_user_map/run.py", arch, sha, out / "map")
    run("tests/ext2_user_map/test_trace.py", out / "map")
    run("tests/integration/check_ext2_boundary.py", out / "map")
    # Run the route oracles and the twelve service exits on the same fixture.
    run("tests/backend_route/run.py", sha, out / "files", "--arch", arch, "--create-exits")
    run("tests/exec_route/run.py", arch, sha, out / "exec")
    run("tests/stream_write/run.py", arch, sha, out / "stream")
    run("tests/stream_write/audit.py", out / "stream")
    run("tests/namespace/run.py", arch, sha, out / "namespace")
    run("tests/namespace/audit.py", out / "namespace")
    run("tests/namespace/policy.py", arch, sha, out / "placement")
    run("tests/namespace/policy_audit.py", out / "placement")
    vfs = subprocess.check_output(["git", "show", sha + ":src/kernel/vfs.c"], cwd=ROOT)
    if b"covers_mount(" in vfs:  # older published revisions predate this contract
        run("tests/namespace/run.py", arch, sha, out / "topology", "--topology", "check")
    run("tests/capacity/run.py", arch, sha, out / "capacity")
    run("tests/capacity/audit.py", out / "capacity")
    run("tests/capacity/run.py", arch, sha, out / "inodes", "--inodes")
    run("tests/capacity/audit.py", out / "inodes")
    for backend in ("ext2", "fat32"):
        run("tests/ext2_overwrite/run.py", arch, sha, out / backend, "--backend", backend)
    run("tests/file_block_handoff/run.py", arch, sha, out / "block", *(["--ack"] if args.ack else []))

    run("tests/file_block_handoff/cascade.py", arch, out / "cascade", "--candidate", sha)
    run("tests/console_svc/run_lines.py", arch, sha, out / "lines")
    run("tests/stall/run.py", arch, sha, out / "stall")
    run("tests/redo_growth/run.py", arch, sha, out / "redo-growth")
    if (out / "stream/append.txt").exists():
        run("tests/redo_growth/run.py", arch, sha, out / "redo-extent", "--extent")
        run("tests/stall/run.py", arch, sha, out / "stall-page", "--page")

    print(f"{arch} integration checks PASS. See files/routes.csv for service coverage.")


if __name__ == "__main__":
    main()
