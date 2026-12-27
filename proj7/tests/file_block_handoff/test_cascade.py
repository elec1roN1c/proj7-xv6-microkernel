"""Reject missing, duplicated and inconsistent observations from a real cascade run."""
from pathlib import Path
import re
import shutil
import sys
import tempfile

from audit_cascade import audit, audit_log


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError(f"accepted inconsistent evidence: {fn.__name__}")


def check(folder):
    info = audit(folder)
    log = (folder / "run.log").read_text()
    questions = list(map(int, (folder / "nonces.txt").read_text().split()))
    reject(audit_log, log, questions[::-1])
    hits = 0
    for line in log[log.index("joint app "):].splitlines(True):
        if line.startswith(("joint ", "chain ")):
            for replacement in ("", line * 2):
                prefix, target, rest = log.rpartition(line)
                reject(audit_log, prefix + replacement + rest, questions)
                hits += 1
    # Tie a reply to the wrong token, and a block retry to the wrong target.
    bad = re.sub(r"(chain reply .* )\d+( 4\n)", r"\g<1>1\2", log, count=1)
    reject(audit_log, bad, questions)
    wrong = re.sub(rf"(joint block {info['block'][1]} .* 1 )1 1\n", r"\g<1>2 1\n", log, count=1)
    reject(audit_log, wrong, questions)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for p in folder.iterdir():
            if p.suffix in (".xv6", ".log", ".txt"):
                shutil.copyfile(p, root / p.name)
        for p in root.glob("*.xv6"):
            original = p.read_bytes()
            # A change outside the named file and the receipt also matters.
            p.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            reject(audit, root)
            p.write_bytes(original)
            hits += 1
        audit(root)
    print(f"{folder} PASS, {hits + 3} inconsistent captures rejected")


if __name__ == "__main__":
    for name in sys.argv[1:]:
        check(Path(name))
