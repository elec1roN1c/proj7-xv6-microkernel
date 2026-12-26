"""Self-test the crash replay against altered copies, never the captured images."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile

from replay_ack import verify


def check(case, name):
    with redirect_stdout(io.StringIO()):
        verify("loongarch", None, case, name, False, True, True, True, True)


def test(root):
    edits = [
        ("ok", "io.json", None, "confirmed"),
        ("ok", "confirm.img", 2048, "confirm.img"),
        ("ok", "confirmed.img", 1536, "unexpected folded write footprint"),
        ("ok", "receipt-only.img", 2048, "receipt-only"),
        ("bad-offset", "ack.img", 1024+100, "ack.img"),
        ("interleave", "reuse.img", 2048, "commit still pending"),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        for name, file, offset, reason in edits:
            case = Path(tmp) / name
            if not case.exists():
                shutil.copytree(root / "cases/loongarch-narrow" / name, case)
                check(case, name)
            path = case / file
            original = path.read_bytes()
            if offset is None:
                stats = json.loads(original)
                stats["confirmed"]["wr_bytes"] += 512
                path.write_text(json.dumps(stats))
            else:
                raw = bytearray(original)
                raw[offset] ^= 3 if offset != 1536 else 1
                path.write_bytes(raw)
            try:
                check(case, name)
            except ValueError as error:
                if reason not in str(error):
                    raise
                print("rejected", name, file)
            else:
                raise ValueError(f"accepted altered {name}/{file}")
            path.write_bytes(original)


if __name__ == "__main__":
    test(Path(sys.argv[1]))
