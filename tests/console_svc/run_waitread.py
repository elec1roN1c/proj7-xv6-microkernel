"""Check a console reader blocked across a service replacement.

waitread runs in the foreground (the shell is in wait, not reading),
kills the console service, and its child blocks in read(0).  Once the
replacement is ready the script types a line; the reader must return
that line with its bytes intact.
"""

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for logs")
    parser.add_argument("--arch", choices=("riscv", "loongarch", "both"), default="both")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True)
    print(f"Logs: {output}", flush=True)

    repo = Path(__file__).resolve().parents[2]
    src = repo / "src"
    arches = ("riscv", "loongarch") if args.arch == "both" else (args.arch,)

    for arch in arches:
        build_log = output / f"{arch}-build.log"
        with build_log.open("wb") as log:
            for targets in (("clean",), ("-j4", "kernel/kernel", "fs.img")):
                subprocess.run(
                    ["make", f"ARCH={arch}", *targets],
                    cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True,
                )

        serial_log = output / f"{arch}-serial.log"
        qemu = subprocess.Popen(
            ["make", f"ARCH={arch}", "CPUS=3", "qemu"],
            cwd=src, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, preexec_fn=os.setsid,
        )
        os.set_blocking(qemu.stdout.fileno(), False)
        log = bytearray()

        def drain():
            try:
                chunk = os.read(qemu.stdout.fileno(), 4096)
                if chunk:
                    log.extend(chunk)
            except BlockingIOError:
                pass

        def wait_for(text, timeout):
            end = time.time() + timeout
            while time.time() < end:
                drain()
                if text in log.decode("utf-8", "replace"):
                    return True
                time.sleep(0.2)
            return False

        ok = False
        try:
            if not wait_for("init: starting sh", 60):
                raise RuntimeError("no shell")
            time.sleep(0.5)
            qemu.stdin.write(b"consoletest waitread\n")
            qemu.stdin.flush()
            if not wait_for("waitread: killed=", 60):
                raise RuntimeError("no replacement marker")
            time.sleep(0.5)
            qemu.stdin.write(b"HELLO_INPUT\n")
            qemu.stdin.flush()
            ok = wait_for("waitread: PASS", 60)
        finally:
            os.killpg(os.getpgid(qemu.pid), 15)
            try:
                qemu.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(qemu.pid), 9)

        text = log.decode("utf-8", "replace")
        serial_log.write_text(text, encoding="utf-8")
        problems = []
        for needle in ("waitread: killed=", "waitread: got HELLO_INPUT", "waitread: PASS"):
            if text.count(needle) < 1:
                problems.append(f"missing {needle!r}")
        for needle in ("waitread: no replacement", "waitread: child failed", "panic:", "kerneltrap"):
            if needle in text:
                problems.append(f"unexpected {needle!r}")
        if not ok:
            problems.append("timeout waiting for PASS")
        if problems:
            print(f"waitread: FAIL ({arch}): {'; '.join(problems)}", flush=True)
            sys.exit(1)
        print(f"waitread: PASS ({arch})", flush=True)


if __name__ == "__main__":
    main()
