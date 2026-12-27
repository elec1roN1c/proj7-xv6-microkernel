"""Verify valid placement alternatives and reject malformed proposals."""
import argparse
import json
from pathlib import Path
import hashlib
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from capacity.audit_dirs import ext2, fat32, volumes, xv6, compare
from service.audit_root_write import require


def read_stage(out, tag, kind):
    log = (out / f"{tag}.log").read_text()
    require(f"capacity {kind} accept PASS\n" in log, (tag, kind, "accept"))
    require(f"directory {kind} {kind} accept PASS\n" in log, (tag, kind, "directory"))
    image = volumes(out, tag)
    free = (xv6(image[0], kind), ext2(out / f"{tag}.ext2", image[1], kind),
            fat32(image[2], kind))
    require(all(value >= 0 for value in free), (tag, kind, free))


def audit(out):
    counts = json.loads((out / "counts.json").read_text())
    seed = volumes(out, "seed")
    accepted = {}
    for mode in ("default", "swap"):
        for kind in (1, 2, 3):
            tag = f"{mode}{kind}"
            read_stage(out, tag, kind)
            accepted[(mode, kind)] = volumes(out, tag)
            for dev in ((1, 2) if kind == 1 else (1, 2, 3)):
                key = f"{tag}-{dev}"
                before, after = counts.pop(key)
                require(after["wr_operations"] > before["wr_operations"] and
                        after["wr_bytes"] > before["wr_bytes"], key)
            cold = f"cold-{tag}"
            cold_log = (out / f"{cold}.log").read_text()
            for dev in ((1, 2) if kind == 1 else (1, 2, 3)):
                require(f"capacity {dev} verify PASS\n" in cold_log, (cold, dev))
            require(compare(accepted[(mode, kind)], volumes(out, cold)) == (True, True, True),
                    (cold, "cold image differs"))
            for dev in ((1, 2) if kind == 1 else (1, 2, 3)):
                before, after = counts.pop(f"{cold}-{dev}")
                require(after["wr_operations"] == before["wr_operations"] and
                        after["wr_bytes"] == before["wr_bytes"], f"{cold}-{dev}")
        for kind in (1, 2, 3):
            if kind == 1:
                require(accepted[(mode, kind)][0] != seed[0] or
                        accepted[(mode, kind)][1] != seed[1], (mode, kind, "no placement"))
            else:
                require(compare(accepted[(mode, kind)], seed) != (True, True, True),
                        (mode, kind, "no placement"))
    require(accepted[("default", 1)] != accepted[("swap", 1)] or
            accepted[("default", 2)] != accepted[("swap", 2)] or
            accepted[("default", 3)] != accepted[("swap", 3)],
            "alternative policies produced identical images")
    for mode in ("omit", "alias", "extra", "stale"):
        log = (out / f"{mode}.log").read_text()
        for kind in (1, 2, 3):
            require(f"capacity {kind} deny PASS\n" in log, (mode, kind, "deny"))
        require(compare(seed, volumes(out, mode)) == (True, True, True),
                (mode, "image changed"))
        for kind in (1, 2, 3):
            for dev in ((1, 2) if kind == 1 else (1, 2, 3)):
                before, after = counts.pop(f"{mode}{kind}-{dev}")
                require(after["wr_operations"] == before["wr_operations"] and
                        after["wr_bytes"] == before["wr_bytes"],
                        (mode, kind, dev, "device write"))
    require(not counts, sorted(counts))
    print(out, "valid alternatives, four malformed plans and cold reopens PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    audit(parser.parse_args().out)
