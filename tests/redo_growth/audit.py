"""Validate full root partitions and the exact number of completed device writes."""
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from service.audit_root_write import require
from stream_write.audit import root_file

B = 1024


def audit(out):
    raw = json.loads((out / "counters.json").read_text())
    stages = ["before", "staged", "header", "home", "done"]
    writes = [(5, 5), (1, 1), (5, 5), (2, 2)]
    if "page" in raw:
        stages.insert(1, "page")
        writes[:1] = [(1, 4), (1, 1)]
    require(list(raw) == stages, out)
    images = {s: (out / f"{s}.xv6").read_bytes() for s in stages}
    for a, b, (n, kib) in zip(stages, stages[1:], writes):
        require(raw[b]["wr_operations"] - raw[a]["wr_operations"] == n and
                raw[b]["wr_bytes"] - raw[a]["wr_bytes"] == kib * B, (out, b))
    live = (out / "live.log").read_text()
    require(live.count("redo 13 blocks PASS") == 1 and "FAIL" not in live, out)
    base, staged, header = (images[s] for s in ("before", "staged", "header"))
    start, = struct.unpack_from("<I", base, B+20)
    pos = start * B
    count, *dest = struct.unpack_from("<6I", header, pos)
    require(count == len(set(dest)) == 5 and dest[-1] == 1, dest)

    # The header must be the first point where any redone slot is visible.
    expected = bytearray(base)
    for i in range(1, 6):
        area = slice(pos + i*B, pos + (i+1)*B)
        expected[area] = staged[area]
        if i == 4 and "page" in images:
            require(expected == images["page"], "early publication of fifth slot")
    require(expected == staged, "writes outside redo slots")
    expected[pos:pos+24] = header[pos:pos+24]
    require(expected == header, "unexpected home change before publish")
    for i, block in enumerate(dest, 1):
        expected[block*B:(block+1)*B] = staged[pos+i*B:pos+(i+1)*B]
    require(expected == images["home"], "home != staged replay")
    struct.pack_into("<I", expected, pos, 0)

    payload = b"".join(struct.pack("<I", 0x12340000+i) for i in range(13*256))
    ino, data, blocks = root_file(expected, "edge")
    require(data == payload and len(blocks) == 13 and blocks[-1] >> 32, "first indirect")
    magic, state, req, obj, off, n, result = struct.unpack_from("<IIQIIIi", expected, B+64)
    require(req >> 32 and (magic, state, obj, off, n, result) ==
            (0x31525746, 1, ino, 12*B, B, B), "receipt was not in transaction")
    for phase in stages[:-1]:
        cold = (out / f"{phase}-cold.xv6").read_bytes()
        log = (out / f"{phase}.log").read_text()
        published = phase in ("header", "home")
        size = 13 if published else 12
        require(cold == (expected if published else images[phase]), phase)
        require(root_file(cold, "edge")[:2] == (ino, payload[:size*B]), phase)
        require(log.count("recovering tail ") == (5 if published else 0) and
                log.count(f"redo {size} blocks PASS") == 1 and "FAIL" not in log, phase)
    struct.pack_into("<I", expected, B+68, 2)
    require(images["done"] == expected, "only clearing and ACK should remain")
    print(out.name, len(stages)-1, "cold boots PASS, redo", raw["staged"]["wr_operations"] -
          raw["before"]["wr_operations"], "writes, 5120 B, receipt", req, flush=True)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        audit(Path(arg))
