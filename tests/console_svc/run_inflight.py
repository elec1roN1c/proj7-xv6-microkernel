"""Check console-service replacement while output is in flight.

The test build of svcconsole exits after writing the first two bytes of
"KILLNOW"; the replacement must drain the remaining bytes exactly once.
An independent child keeps counting through a pipe while the service is
down.
"""

import argparse
import os
import subprocess
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory


def replace_once(path, before, after):
    source = path.read_text()
    if source.count(before) != 1:
        raise ValueError(f"Expected one injection point in {path}")
    path.write_text(source.replace(before, after))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for build and serial logs")
    parser.add_argument("--arch", choices=("riscv", "loongarch", "both"), default="both")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    print(f"Logs: {output}", flush=True)

    repo = Path(__file__).resolve().parents[2]
    runner = repo / "tests/runner/run_qemu_case.py"
    source_paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "src"],
        cwd=repo,
    )

    with TemporaryDirectory(prefix="proj7-console-inflight-") as checkout:
        snapshot = Path(checkout)
        for name in os.fsdecode(source_paths).strip("\0").split("\0"):
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(repo / name, target, follow_symlinks=False)

        svc = snapshot / "src/user/svcconsole.c"
        replace_once(
            svc,
            "static int linelen;",
            "static int linelen;\nstatic int killseq;",
        )
        replace_once(
            svc,
            "  R(THR) = c;\n  poll_rx();\n}",
            "  R(THR) = c;\n"
            "  poll_rx();\n"
            "  if(c == 'I' && killseq){\n"
            "    logmsg(\"svcconsole: inflight exit\\n\");\n"
            "    exit(1);\n"
            "  }\n"
            "  killseq = c == 'K';\n"
            "}",
        )

        commands = snapshot / "commands.txt"
        commands.write_text("consoletest inflight\n")

        arches = ("riscv", "loongarch") if args.arch == "both" else (args.arch,)
        for arch in arches:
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
                    "python3", str(runner), "--case", f"console-inflight-{arch}",
                    "--xv6-dir", str(snapshot / "src"), "--commands", str(commands),
                    "--log", str(serial_log), "--cpus", "3", "--prompt-wait",
                    "--cmd-timeout", "120",
                    "--expect-count", "svcconsole: inflight exit", "1",
                    "--expect-count", "coninflight: old=", "1",
                    "--expect-count", "coninflight: counter=64", "1",
                    "--expect-count", "coninflight: PASS", "1",
                    "--expect-count", "KILLNOW", "1",
                    "--expect-count", "RECOVERED", "1",
                    "--reject", "coninflight: no replacement",
                    "--reject", "coninflight: counter failed",
                    "--reject", "panic:", "--reject", "kerneltrap",
                ],
                env={**os.environ, "ARCH": arch}, check=True,
            )
            print(f"console in-flight: PASS ({arch})", flush=True)


if __name__ == "__main__":
    main()
