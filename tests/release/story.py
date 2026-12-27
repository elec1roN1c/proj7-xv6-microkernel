#!/usr/bin/env python3
"""Build the offline six-case replay from QEMU logs and raw root partitions."""
import argparse
import csv
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests"))
from service.audit_root_write import audit, read_block, RECEIPT, RECEIPT_OFFSET, require

PAGE = ROOT / "docs/proj7-defense/result.html"
ARCHES = ("riscv", "loongarch")
WINDOWS = {"before": "before", "commit": "observed", "ack": "ack"}


def snapshot(path, inode):
    with path.open("rb") as disk:
        sb = read_block(disk, 1)
        table, = struct.unpack_from("<I", sb, 24)
        record = read_block(disk, table + inode // 16)
        length, block = struct.unpack_from("<II", record, inode % 16 * 64 + 8)
        state = RECEIPT.unpack_from(sb, RECEIPT_OFFSET)
        return dict(text=read_block(disk, block)[:length].decode("ascii"), block=block,
                    state=state[1], receipt=[str(x) for x in state])


def collect(folder, window):
    audit(folder, window)
    raw = (folder / "run.log").read_text()
    lines = re.findall(r"^fsw(?:check: .*|trace: .* op=1792[234] .*)$", raw, re.M)
    begin = re.search(r"begin pid=(\d+) fs=(\d+) ino=(\d+)", raw)
    end = re.search(r"end ret=(-?\d+) fs=(\d+)", raw)
    check = (folder / "check.log").read_text()
    cold = "fswcheck: check" + ("-before" if window == "before" else "") + " PASS"
    require(begin and end and cold in check and "FAIL" not in raw+check, folder)
    events = [dict(re.findall(r"(\w+)=(-?\d+)", s)) for s in lines if "trace: recv" in s]
    write, recovery, ack, alias, final = events
    require([e["op"] for e in events] == ["17922", "17924" if window == "ack" else "17923",
            "17924", "17922", "17924"], folder)
    require(write["id"] == recovery["id"] == ack["id"] and alias["id"] == final["id"], folder)
    require(ack["fs"] == alias["fs"] == end[2] != begin[2] and
            int(end[1]) == (-1 if window == "before" else 4), folder)
    require(all(e["app"] == begin[1] for e in events), folder)
    old = snapshot(folder / "at-window.img", int(begin[3]))
    new = snapshot(folder / "disk.img", int(begin[3]))
    return dict(pid=begin[1], old=begin[2], new=end[2], inode=begin[3], ret=end[1],
                first=write["id"], second=alias["id"], offset=alias["off"],
                cut=old, disk=new, trace=lines, cold=cold, folder=folder.name)


def live(out):
    out.mkdir(parents=True)
    if (ROOT / "VERSION").exists():
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["bash", "tests/release/check_export.sh", Path(tmp) / "check.git"],
                           cwd=ROOT, check=True)
        revision = (ROOT / "VERSION").read_text().split()[1]
        selection = []
    else:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        selection = ["--candidate", revision]
    for arch in ARCHES:
        subprocess.run([sys.executable, "tests/integration/run_fs_write.py", arch,
                        str(out / arch / "root"), "--extra-windows", *selection], cwd=ROOT, check=True)
    (out / "revision").write_text(revision + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="run both guests into a new directory")
    mode.add_argument("--check", action="store_true", help="compare the bundled page with extracted evidence")
    args = parser.parse_args()
    folder = args.directory.resolve()
    if args.run:
        live(folder)
    version = folder / "matrix/version"
    rev = (version if version.is_file() else folder / "revision").read_text().splitlines()[0]
    data = {"revision": rev}
    for arch in ARCHES:
        root = folder / arch / "root"
        if (root / "candidate.txt").exists():
            require((root / "candidate.txt").read_text().strip() == rev, arch)
        data[arch] = {w: collect(root / name, w) for w, name in WINDOWS.items()}
    start, rest = PAGE.read_text().split('<script type="application/json" id="evidence">')
    recorded, end = rest.split("</script>", 1)
    if args.check:
        require(data == json.loads(recorded), "replay does not match the raw evidence")
        page = (ROOT / "submit/proj7-final/index.html").read_text(encoding="utf-8")
        raw = page.split('<script id="frozen" type="application/json">')[1].split("</script>")[0]
        overview = json.loads(raw)
        require(data == overview["runs"], "overview and replay differ")
        for batch in ("root", "repeat"):
            table = ROOT / "tests/evidence/proj7-perf-current-1226" / (batch + ".csv")
            rows = list(csv.DictReader(table.read_text().splitlines()))
            for arch in ARCHES:
                values = [float(r["paired_vs_buaa_pct"]) for r in rows
                          if r["arch"] == arch and r["variant"] == "candidate"]
                require(values == [v for _, v in overview["perf"][batch][arch]], (arch, batch))
        print("Replay data match all six runs and both performance tables", rev)
    else:
        output = folder / "result.html"
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
        output.write_text(start + '<script type="application/json" id="evidence">' + payload + "</script>" + end)
        print("Offline page", output)


if __name__ == "__main__":
    main()
