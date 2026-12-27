"""Check a console service death after physical output and before the IPC reply."""

import argparse
import os
from pathlib import Path
from shutil import copy2
import subprocess
from tempfile import TemporaryDirectory


def replace_once(path, before, after):
    source = path.read_text()
    if source.count(before) != 1:
        raise ValueError(f"Expected one injection point in {path}")
    path.write_text(source.replace(before, after))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for build and serial logs")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True)
    print(f"Logs: {output}", flush=True)
    repo = Path(__file__).resolve().parents[2]

    with TemporaryDirectory(prefix="proj7-console-inflight-") as checkout:
        snapshot = Path(checkout)
        paths = subprocess.check_output(
            ["git", "ls-files", "-z", "--", "src", "tests"],
            cwd=repo,
        )
        for name in os.fsdecode(paths).strip("\0").split("\0"):
            target = snapshot / name
            target.parent.mkdir(parents=True, exist_ok=True)
            copy2(repo / name, target, follow_symlinks=False)

        # Send eight bytes through the UART, then terminate before ipc_reply.
        replace_once(
            snapshot / "src/user/svcconsole.c",
            "        }\n      }\n    }\n    ipc_reply",
            "        }\n"
            "        if(i == 7 && data[0] == '[' && data[1] == 'u' && data[2] == 'a')\n"
            "          exit(1);\n"
            "      }\n    }\n    ipc_reply",
        )
        replace_once(
            snapshot / "src/user/svctest.c",
            "  check_console();",
            '  const char fault[] = "[uart-fault] must not be replayed\\n";\n'
            '  const char recovery[] = "\\nsvctest: in-flight output recovered\\n";\n'
            '  int old = svc_lookup(SVC_CONSOLE);\n'
            '  check(old > 0, "initial console service");\n'
            '  check(write(1, fault, sizeof(fault) - 1) == -1, "in-flight write returned an error");\n'
            '  check(find_service(SVC_CONSOLE, old) > 0, "in-flight service replacement");\n'
            '  check(write(1, recovery, sizeof(recovery) - 1) == sizeof(recovery) - 1,\n'
            '        "write to the replacement");\n'
            '  check_console();',
        )
        commands = snapshot / "commands.txt"
        commands.write_text("svctest\n")
        for arch in ("riscv", "loongarch"):
            run_env = {**os.environ, "ARCH": arch}
            with (output / f"{arch}-console-inflight.log").open("wb") as log:
                for targets in (("clean",), ("-j4", "kernel/kernel", "fs.img")):
                    subprocess.run(
                        ["make", "-C", "src", f"ARCH={arch}", *targets],
                        cwd=snapshot, stdout=log, stderr=subprocess.STDOUT, check=True,
                    )
                subprocess.run(
                    [
                        "python3", "tests/runner/run_qemu_case.py",
                        "--case", f"console-inflight-{arch}", "--xv6-dir", "src",
                        "--commands", str(commands), "--cpus", "3", "--prompt-wait",
                        "--cmd-timeout", "60",
                        "--log", str(output / f"{arch}-console-inflight.serial.log"),
                        "--expect-count", "[uart-fa", "1",
                        "--expect-count", "svctest: in-flight output recovered", "1",
                        "--expect-count", "svctest: PASS", "1",
                        "--reject", "must not be replayed",
                        "--reject", "svctest: FAIL", "--reject", "panic:",
                    ],
                    cwd=snapshot, env=run_env, stdout=log, stderr=subprocess.STDOUT, check=True,
                )
            print(f"console in-flight: PASS ({arch})", flush=True)


if __name__ == "__main__":
    main()
