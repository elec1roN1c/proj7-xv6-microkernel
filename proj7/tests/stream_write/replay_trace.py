"""Replay the original incomplete trace and the controlled console-delay experiment."""
from pathlib import Path
import re
import sys

from audit import audit, audit_large, require


def incomplete(folder, rx, admit):
    # audit_large checks both guest results and all 270 data blocks before counting lines.
    try:
        audit_large(folder, True)
    except ValueError as error:
        if str(error) == f"large trace incomplete: rx={rx} admit={admit}, expected 275 each":
            return
        raise
    raise ValueError(f"accepted incomplete trace: {folder}")


def replay(root):
    revision, tree = (root / "version").read_text().splitlines()
    initial = root / "initial"
    sha, arch = (initial / "revision.txt").read_text().split()
    run = (initial / "export.log").read_text().splitlines()
    require(arch == "loongarch" and f"acceptance {revision}" in run and
            f"Verified source tree {tree}, temporary local commit {sha}" in run and
            run[-1] == "EXIT:1", "original export mismatch")
    incomplete(initial, 272, 249)
    require((root / "new/probe.c").read_bytes() == Path(__file__).with_name("probe.c").read_bytes(),
            "wrong stream probe")
    for arch in ("riscv", "loongarch"):
        old, new = (root / stage / (arch + "0") for stage in ("old", "new"))
        drops = re.findall(r"diag dropped (\d+)", (old / "large.log").read_text())
        require(drops and int(drops[-1]) == 23097, old)
        incomplete(old, 53, 52)
        require("diag dropped" not in (new / "large.log").read_text() and
                audit_large(new, True) == (275, 275493), new)
        normal = root / "normal" / arch
        require((normal / "revision.txt").read_text().split() == [revision, arch], normal)
        audit(normal)
        print(arch, "console-delay control rejected, new probe 275 pairs and 275493 bytes PASS")


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
