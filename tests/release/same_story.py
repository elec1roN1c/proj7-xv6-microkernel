"""Build or check the same-byte overwrite replay from archived serial and disk evidence."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import re
import sys
import tarfile
from tempfile import TemporaryDirectory

from story import ARCHES, ROOT, require, snapshot

sys.path.insert(0, str(ROOT / "tests/integration"))
from same_write import audit
from fs_write_trace import WRITE, parse


def collect(arch, case):
    with redirect_stdout(None):
        audit(arch, case)
    raw = (case / "run.log").read_text()
    events, begin, end = parse(raw, -1 if case.name == "before" else 4)
    first, alias = [e.fields for e in events if e.matches("recv", op=WRITE)]
    inode = begin.fields["ino"]
    cold, = [s for s in (case / "check.log").read_text().splitlines() if s.startswith("fswcheck: check")]
    return dict(pid=str(begin.fields["pid"]), old=str(begin.fields["fs"]), new=str(end.fields["fs"]),
                inode=str(inode), ret=str(end.fields["ret"]), first=str(first["id"]),
                second=str(alias["id"]), offset=str(alias["off"]), folder=case.name, cold=cold,
                cut=snapshot(case / "at-window.img", inode), disk=snapshot(case / "disk.img", inode),
                trace=re.findall(r"^fsw(?:check: .*|trace: .* op=1792[234] .*|trace: status-read .*)$", raw, re.M))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        with tarfile.open(ROOT / "tests/evidence/proj7-same-write-1227/dual.tar.xz") as archive:
            archive.extractall(folder, filter="data")
        version = (ROOT / "tests/evidence/proj7-acceptance-1226/version").read_text().splitlines()
        require((folder / "VERSION").read_text().splitlines()[1:] ==
                ["source-tree " + version[1], "acceptance " + version[0]], "wrong same-write source tree")
        data = {a: {w: collect(a, folder / a / w) for w in ("before", "commit")} for a in ARCHES}
    if args.check:
        page = (ROOT / "submit/proj7-final/index.html").read_text(encoding="utf-8")
        blobs = re.findall(r'<script id="same" type="application/json">(.*?)</script>', page, re.S)
        require(len(blobs) == 1 and json.loads(blobs[0]) == data, "same-write page differs from evidence")
        print("Same-byte replay matches all four runs")
    else:
        print(json.dumps(data, separators=(",", ":")).replace("<", r"\u003c"))
