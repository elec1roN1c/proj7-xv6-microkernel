"""Unit checks for the v1 ext2 read route checker.

Uses the archived LoongArch baseline snapshot and a synthetic v1 trace so
the checker can be validated before A/B's op-4 sender and service land.
"""

import csv
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_ext2_read_route as checker

BASE = HERE.parent / "evidence" / "proj7-c-ext2-route-proof" / "baseline-loongarch"
ROWS = {
    row["phase"]: row
    for row in csv.DictReader((BASE / "routes.csv").open(newline=""))
    if row["backend"] == "ext2" and row["boot"] == "cold"
}
SERIAL = (BASE / "kernel-route-ext2-cold.txt").read_text()


def v1_trace(read_line="route read 6 9 4 15 0 8 2 9223372036854775907", blk="164", extra=""):
    body = "route fs 6 9 4 15 0 8\n" + read_line + ("\n" + extra if extra else "")
    head = SERIAL.split("route begin read\n", 1)[0]
    tail = SERIAL.split("route end 8\n", 1)[1]
    return (head + "route begin read\n" + body +
            "\nroute blk 6 5 1 2 " + blk + " 1\nroute end 8\n" + tail)


def expect_reject(name, serial):
    try:
        checker.v1_checks(BASE, serial, ROWS)
    except SystemExit as exc:
        print(f"{name}: rejected ({exc})")
        return
    raise SystemExit(f"{name}: checker accepted a bad trace")


def check_modes():
    for arch in ("riscv", "loongarch"):
        for data in ("baseline", "v1"):
            for flag in ([], ["--old"]):
                src = BASE.parent / f"{data}-{arch}"
                result = subprocess.run([sys.executable, checker.__file__, src, *flag],
                                        text=True, capture_output=True)
                ok = bool(flag) == (data == "baseline")
                if result.returncode != int(not ok) or (not ok and "wrong read mode" not in result.stderr):
                    raise SystemExit(f"unexpected result for {src} {flag}: {result}")
                print(arch, data, flag, "accepted" if ok else "rejected")


def main():
    check_modes()
    checker.old_checks(BASE, SERIAL, ROWS)
    checker.v1_checks(BASE, v1_trace(), ROWS)
    print("good v1 trace: accepted")

    # 1. Wrong target block (even if data would look the same).
    expect_reject("wrong target block", v1_trace(blk="165"))
    # 2. Missing receive record: the service never reports the read.
    expect_reject("missing receive record", v1_trace(read_line="route map 9 15 0 164"))
    # 3. Old PID substituted for the current file service.
    expect_reject("old PID", v1_trace(read_line="route read 5 9 4 15 0 8 2 9223372036854775907"))
    # 4. Kernel old-map hit inside the migrated range.
    expect_reject("kernel map hit", v1_trace(extra="route map 9 15 0 164"))
    expect_reject("double-indirect kernel map", v1_trace(extra="route map 9 15 274432 172"))
    # 5. Old op 2 request still used for the migrated read.
    expect_reject("old op 2", v1_trace(extra="route fs 6 9 2 164 0 8"))
    expect_reject("wrong reopened inode", v1_trace().replace("route inode 2 15", "route inode 2 16"))
    expect_reject("mismatched delivery", v1_trace().replace("route fs 6 9 4 15", "route fs 6 9 4 16"))
    prefix, body = v1_trace().split("route begin read\n")
    completion = "route blk 6 5 1 2 164 1\n"
    expect_reject("completion before delivery",
                  prefix + "route begin read\n" + completion + body.replace(completion, ""))
    print("check_ext2_read_route v1 negatives: PASS")


if __name__ == "__main__":
    main()
