"""Reproduce the first FAT32 reply mismatch in the upstream and pre-fix controls."""
from pathlib import Path
import sys

from audit import BASE, SEEDS, audit, plan, replay, require, root_file
from layout import fat_allocation
from stream_write.audit import FatImage

BEFORE = "3ebd14679b64528bf6b28453fa7cfd47aedb4491"
AFTER = "87ffbc726839170e86b295d7376fe649bd94f2c2"
FIRST = {
    7349: "dev=3 step=818 s 3 0 0: got 1023, expected 4",
    14029: "dev=3 step=98 r 5 0 1024: got 1024, expected 0",
    32817: "dev=3 step=200 r 1 0 4: got d8e9fa10, expected 2d3e4f60",
}


def check_error(expected, function, *args):
    try:
        function(*args)
    except ValueError as error:
        if str(error) == expected:
            return
        raise
    raise ValueError("missing control failure: " + expected)


def check(out):
    for arch in ("riscv", "loongarch"):
        for version in (BASE, BEFORE, AFTER):
            run = out / version[:7] / arch
            require((run / "revision").read_text().strip() == version, run)
            for seed in SEEDS if version == BASE else (14029,):
                path = run / f"{seed}-3"
                if version == AFTER:
                    audit(path, arch, False)
                    continue
                disk = (path / "root.img").read_bytes()
                tape = root_file(disk, "steps")[1]
                require(tape == plan(seed), path)
                log = (path / "live.log").read_text()
                # A guest printf may land inside the concurrent service-ready banner.
                require(f"qemu-system-{arch}64 " in log and "-smp 3 " in log and
                        "FAIL" not in log and log.count("replace ") ==
                        (0 if version == BASE else 9), path)
                for dev in (1, 2, 3):
                    replies = root_file(disk, "live" + str(dev))[1]
                    require(f"fsmodel live {dev} bytes={len(replies)}\n" in log, path)
                    if dev == 3:
                        check_error(FIRST[seed], replay, dev, tape, replies)
                    else:
                        replay(dev, tape, replies)
                if version == BEFORE:
                    check_error("FAT32 lost cluster", fat_allocation, FatImage(path / "fat.gz"))
                print(arch, version[:7], seed, FIRST[seed])


if __name__ == "__main__":
    check(Path(sys.argv[1]))
