"""Check xv6 root-file reads when svcfs exits before replying to a block request."""

import argparse
import os
from pathlib import Path
from shutil import copy2
import subprocess
from tempfile import TemporaryDirectory

from run_inflight import replace_once


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for build and serial logs")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True)
    print(f"Logs: {output}", flush=True)
    repo = Path(__file__).resolve().parents[2]
    runner = repo / "tests/runner/run_qemu_case.py"
    injection = repo / "tests/evidence/proj7-b-read/inflight-injection.c.txt"
    source_paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "src"],
        cwd=repo,
    )

    with TemporaryDirectory(prefix="proj7-fs-inflight-") as checkout:
        snapshot = Path(checkout)
        for name in os.fsdecode(source_paths).strip("\0").split("\0"):
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(repo / name, target, follow_symlinks=False)

        replace_once(snapshot / "src/kernel/block.c", "  brelse(bp);\n  return result;\n",
                     injection.read_text())
        commands = snapshot / "commands.txt"
        commands.write_text("svctest\n")
        for arch in ("riscv", "loongarch"):
            build_log = output / f"{arch}-build.log"
            serial_log = output / f"{arch}-serial.log"
            with build_log.open("wb") as log:
                for targets in (("clean",), ("-j4", "kernel/kernel", "fs.img")):
                    subprocess.run(
                        ["make", "-C", "src", f"ARCH={arch}", *targets],
                        cwd=snapshot, stdout=log, stderr=subprocess.STDOUT, check=True,
                    )
            subprocess.run(
                [
                    "python3", str(runner), "--case", f"fs-inflight-{arch}",
                    "--xv6-dir", str(snapshot / "src"), "--commands", str(commands),
                    "--log", str(serial_log), "--cpus", "3", "--prompt-wait",
                    "--cmd-timeout", "60",
                    "--expect-count", "fs-read-inflight: exit after block fetch", "1",
                    "--expect-count", "svctest: filesystem read recovered", "1",
                    "--expect-count", "svctest: PASS", "1",
                    "--reject", "svctest: FAIL", "--reject", "panic:", "--reject", "kerneltrap",
                ],
                env={**os.environ, "ARCH": arch}, check=True,
            )


if __name__ == "__main__":
    main()
