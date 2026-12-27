"""Offline negative controls for the exact Rev5 disk comparison."""
import lzma
from pathlib import Path
import struct
import sys

from run import ARCHES, check_cut
from cut import BS, geometry


def patch(raw, off, value):
    return raw[:off] + struct.pack("<I", value) + raw[off+4:]


def check(out):
    for arch in ARCHES:
        before, after = (lzma.decompress((out / f"{arch}-{name}.xz").read_bytes())
                         for name in ("cut", "recovered"))
        trace = (out / f"{arch}-crash.txt").read_text()
        blocks = check_cut(before, after, trace)
        start = geometry(before)[1]
        header = start * BS
        cases = [
            (patch(before, header, 0), after, trace),
            (patch(before, header+4, start), after, trace),
            (patch(before, header+4, len(before)//BS), after, trace),
            (before, before, trace),
            (before, after[:-1], trace),
            (before, after[:-1] + bytes([after[-1] ^ 1]), trace),
            (before, after, trace.replace("recovering tail", "absent", 1)),
            (before, after, trace.replace("f5 ", "absent ")),
        ]
        if len(blocks) > 1:
            cases.append((patch(before, header+8, blocks[0]), after, trace))
        for i, case in enumerate(cases):
            try:
                check_cut(*case)
            except ValueError:
                continue
            raise AssertionError(f"{arch} accepted invalid case {i}")
        print(arch, "witness PASS and", len(cases), "mutations rejected")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
