"""Baseline (46e9207) ext2 read: exit SVC_FS after receiving a mapped read.

Test-only copy of src; production is unchanged.  Used by C to capture the
old-path "service received, then exited before reply" serial.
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
    parser.add_argument("output", type=Path)
    parser.add_argument("--arch", choices=("riscv", "loongarch", "both"), default="riscv")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    print(f"Logs: {output}", flush=True)

    repo = Path(__file__).resolve().parents[3]
    runner = repo / "tests/runner/run_qemu_case.py"
    source_paths = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "src"],
        cwd=repo,
    )

    with TemporaryDirectory(prefix="proj7-ext2-exit-") as checkout:
        snapshot = Path(checkout)
        for name in os.fsdecode(source_paths).strip("\0").split("\0"):
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(repo / name, target, follow_symlinks=False)

        # Allow the service to report its own exit marker in this copy.
        svc = snapshot / "src/kernel/service.c"
        replace_once(
            svc,
            "CALL(fs_read_block) | CALL(fs_write_request)",
            "CALL(fs_read_block) | CALL(fs_write_request) | CALL(svc_log)",
        )
        filesvc = snapshot / "src/user/svcfs.c"
        replace_once(
            filesvc,
            "  if(svc_ready() < 0)\n    exit(1);",
            "  if(svc_ready() < 0)\n    exit(1);\n"
            "  svc_log(\"svcfs: gen ready\\n\", 16);",
        )
        replace_once(
            filesvc,
            "    } else if(request.op == SVC_FS_READ_EXT2 || request.op == SVC_FS_READ_FAT32){\n",
            "    } else if(request.op == SVC_FS_READ_EXT2 || request.op == SVC_FS_READ_FAT32){\n"
            "      if(request.op == SVC_FS_READ_EXT2 && request.args[3]){\n"
            "        svc_log(\"ext2-read-exit: after receive\\n\", 29);\n"
            "        exit(1);\n"
            "      }\n",
        )
        # Kernel-side one-shot arm: only the first ext2 read carries args[3]=1.
        replace_once(
            snapshot / "src/kernel/file.c",
            "      msg = (struct ipc_msg){ .op = SVC_FS_READ_EXT2, .args = { block, offset % BSIZE, chunk } };",
            "      static int armed;\n"
            "      uint64 arm = 0;\n"
            "      if(!armed){ armed = 1; arm = 1; }\n"
            "      msg = (struct ipc_msg){ .op = SVC_FS_READ_EXT2, .args = { block, offset % BSIZE, chunk, arm } };",
        )

        commands = snapshot / "commands.txt"
        commands.write_text("mkdir /mnt\nmount ext2 /mnt\ncat /mnt/hello.c\necho EXIT_DONE\n")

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
                    "python3", str(runner), "--case", f"ext2-exit-{arch}",
                    "--xv6-dir", str(snapshot / "src"), "--commands", str(commands),
                    "--log", str(serial_log), "--cpus", "3", "--prompt-wait",
                    "--cmd-timeout", "120",
                    "--expect-count", "ext2-read-exit: after receive", "1",
                    "--expect-count", "svcfs: gen ready", "2",
                    "--expect-count", "EXIT_DONE", "2",
                    "--reject", "panic:", "--reject", "kerneltrap",
                ],
                env={**os.environ, "ARCH": arch}, check=True,
            )
            print(f"ext2 exit baseline: PASS ({arch})", flush=True)


if __name__ == "__main__":
    main()
