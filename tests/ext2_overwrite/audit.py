"""Replay the mounted-write admission traces and independent cold reads."""
from pathlib import Path
import sys

from run import verify_route
from service.audit_root_write import require


def audit(arch, rev, root):
    for backend, dev in (("ext2", 2), ("fat32", 3)):
        out = root / backend
        require((out / "revision.txt").read_text().split() == [rev, arch], out)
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
    audit(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
