"""Check block-service generation changes while a block request is in flight.

The test build of svcblock honors SVC_BLOCK_ARM and exits at one of three
points: before dev_kick, after dev_kick, or after completion but before the
IPC reply.  blkinflight then waits for the replacement generation and reads
the same known block (xv6 superblock, magic 0x10203040).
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

    with TemporaryDirectory(prefix="proj7-block-inflight-") as checkout:
        snapshot = Path(checkout)
        for name in os.fsdecode(source_paths).strip("\0").split("\0"):
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(repo / name, target, follow_symlinks=False)

        svc = snapshot / "src/user/svcblock.c"
        replace_once(
            svc,
            "static uint16 used_seen;",
            "static uint16 used_seen;\nstatic int fault_point;",
        )
        replace_once(
            svc,
            "handle(struct ipc_msg *m)\n{\n",
            "handle(struct ipc_msg *m)\n{\n"
            "  if(m->op == SVC_BLOCK_ARM){\n"
            "    fault_point = (int)m->args[0];\n"
            "    m->args[0] = 0;\n"
            "    return 0;\n"
            "  }\n",
        )
        # The injected build also lets the test client submit writes
        # directly.  Production svcblock keeps the kernel-origin check.
        replace_once(
            svc,
            "  if(write && !(m->token & IPC_TOKEN_KERNEL))\n"
            "    return -1;\n"
            "\n",
            "",
        )
        replace_once(
            svc,
            "  if(dev_kick(DEV_BLOCK) < 0)\n"
            "    return -2;\n"
            "\n"
            "  for(;;){",
            "  if(fault_point == 1){\n"
            "    fault_point = 0;\n"
            "    logmsg(\"svcblock: fault before kick\\n\");\n"
            "    exit(1);\n"
            "  }\n"
            "  if(dev_kick(DEV_BLOCK) < 0)\n"
            "    return -2;\n"
            "  if(fault_point == 2){\n"
            "    fault_point = 0;\n"
            "    logmsg(\"svcblock: fault after kick\\n\");\n"
            "    exit(1);\n"
            "  }\n"
            "\n"
            "  for(;;){",
        )
        replace_once(
            svc,
            "  if(dev_ack(DEV_BLOCK, DEV_EV_IRQ) < 0)\n"
            "    return -2;\n"
            "\n"
            "  return status == 0 ? 0 : -1;",
            "  if(dev_ack(DEV_BLOCK, DEV_EV_IRQ) < 0)\n"
            "    return -2;\n"
            "  if(fault_point == 3){\n"
            "    fault_point = 0;\n"
            "    logmsg(\"svcblock: fault after completion\\n\");\n"
            "    exit(1);\n"
            "  }\n"
            "\n"
            "  return status == 0 ? 0 : -1;",
        )

        commands = snapshot / "commands.txt"
        commands.write_text("blkinflight\n")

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
                    "python3", str(runner), "--case", f"block-inflight-{arch}",
                    "--xv6-dir", str(snapshot / "src"), "--commands", str(commands),
                    "--log", str(serial_log), "--cpus", "3", "--prompt-wait",
                    "--cmd-timeout", "120",
                    "--expect-count", "svcblock: fault before kick", "2",
                    "--expect-count", "svcblock: fault after kick", "2",
                    "--expect-count", "svcblock: fault after completion", "2",
                    "--expect-count", "blkinflight: read point=1", "1",
                    "--expect-count", "blkinflight: read point=2", "1",
                    "--expect-count", "blkinflight: read point=3", "1",
                    "--expect-count", "blkinflight: write point=1", "1",
                    "--expect-count", "blkinflight: write point=2", "1",
                    "--expect-count", "blkinflight: write point=3", "1",
                    "--expect-count", "blkinflight: PASS", "1",
                    "--reject", "blkinflight: read point=1 failed",
                    "--reject", "blkinflight: read point=2 failed",
                    "--reject", "blkinflight: read point=3 failed",
                    "--reject", "blkinflight: write point=1 failed",
                    "--reject", "blkinflight: write point=2 failed",
                    "--reject", "blkinflight: write point=3 failed",
                    "--reject", "panic:", "--reject", "kerneltrap",
                ],
                env={**os.environ, "ARCH": arch}, check=True,
            )
            print(f"block in-flight: PASS ({arch})", flush=True)


if __name__ == "__main__":
    main()
