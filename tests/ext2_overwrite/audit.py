"""Replay the mounted-write admission traces and independent cold reads."""
from pathlib import Path
import subprocess
import sys

from run import verify_first, verify_race, verify_removal, verify_route
from service.audit_root_write import require


def audit_claims(arch, out):
    def trace(name, mode):
        text = (out / f"{name}.log").read_text()
        kernel = "kernel" if name.endswith("-cold") else "kernel-overwrite"
        require(text.startswith(f"qemu-system-{arch}64 ") and f"/kernel/{kernel} -smp 3 " in text
                and "cache=directsync" in text and text.count(f"$ ext2overwrite {mode} 0 2\n") == 1
                and text.count("ext2overwrite: PASS\n$ ") == 1
                and not any(s in text for s in ("FAIL", "panic:", "kerneltrap")), name)
        return text.splitlines()

    part = (out / "race.ext2").read_bytes()
    stolen, retry = verify_race(part, trace("race", "race"), trace("race-cold", "racecold"))
    verify_removal(part, (out / "removed.ext2").read_bytes())
    verify_first((out / "claim.ext2").read_bytes(), trace("claim", "claim"))
    trace("claim-cold", "check")
    for name in ("race", "removed", "claim"):
        subprocess.run(["e2fsck", "-fn", out / f"{name}.ext2"], stdout=subprocess.DEVNULL, check=True)
    print(arch, "ext2 allocation race", stolen, "->", retry, "and four rejected plans PASS")


def audit(arch, rev, root, claims=False):
    for backend, dev in (("ext2", 2), ("fat32", 3)):
        out = root / backend
        require((out / "revision.txt").read_text().split() == [rev, arch], out)
        if claims and backend == "ext2":
            audit_claims(arch, out)
        for mode, data in enumerate(("NEXTDATA", "seedDATA", "seNEXTTA", "seedDATA", "seedDATA")):
            folder = out / f"observed-{mode}"
            raw = (folder / "write.txt").read_text()
            cold = (folder / "cold.txt").read_text()
            for log in (raw, cold):
                require(log.startswith(f"qemu-system-{arch}64 ") and " -smp 3 " in log and
                        "cache=directsync" in log and log.count("ext2overwrite: PASS\n$ ") == 1 and
                        not any(err in log for err in ("FAIL", "panic:", "map denied")), folder)
            verify_route(raw.splitlines(), mode, dev)
            count = 4 if mode in (0, 2) else -1
            tail = data[mode+max(0, count):]
            require(f"ext2overwrite: write {count}\n" in raw and
                    f"ext2overwrite: alias {tail} EOF 0\n" in raw and
                    f"ext2overwrite: reopen {data} EOF 0\n" in raw and
                    f"ext2overwrite: cold {data} EOF 0\n" in cold, folder)
        print(arch, backend, "five admissions, shared offsets and cold reads PASS")


if __name__ == "__main__":
    audit(sys.argv[1], sys.argv[2], Path(sys.argv[3]), "--claims" in sys.argv[4:])
