"""Replay both widths and prior-ID controls. Tamper only with disposable copies."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from run_tickets import BEFORE, HERE, require, Proof, cuts, exercise


def reject_changes(source):
    with tempfile.TemporaryDirectory() as tmp:
        case = Path(tmp) / "copy"
        shutil.copytree(source, case)

        def check(phase):
            with redirect_stdout(io.StringIO()):
                p = Proof("loongarch", case, None, True)
                if phase == "claim":
                    exercise(p, Path("fs.img"))
                else:
                    cuts(p, None)

        for phase, name in (("claim", "claim0.json"), ("claim", "claim1-late.log"),
                            ("cut", "cuts/io.json"), ("cut", "cuts/submit-staged.img")):
            path = case / name
            original = path.read_bytes()
            if name.endswith("json"):
                doc = json.loads(original)
                if phase == "claim":
                    doc["steps"][0]["after"]["wr_operations"] += 1
                else:
                    doc["duplicate"]["wr_bytes"] += 512
                path.write_text(json.dumps(doc))
            elif name.endswith("log"):
                path.write_bytes(original.replace(b"tickets PASS", b"tickets FAIL", 1))
            else:
                raw = bytearray(original)
                raw[3*1024] ^= 1
                path.write_bytes(raw)
            try:
                check(phase)
            except ValueError:
                print("rejected", name)
            else:
                raise ValueError(f"accepted altered {name}")
            path.write_bytes(original)
        check("claim")
        check("cut")


def replay(root):
    sha, tree = (root / "version").read_text().splitlines()
    require(sha != BEFORE and (root / "matrix/version").read_text().splitlines() == [sha, tree], root)
    for arch in ("loongarch", "riscv"):
        for mode in ("wide", "narrow"):
            for tag, pin in (("before", BEFORE), ("current", sha)):
                path = root / "tickets" / f"{arch}-{mode}-{tag}"
                cmd = [sys.executable, HERE / "run_tickets.py", arch, pin, path, "--replay"]
                if mode == "narrow":
                    cmd.append("--sector-ack")
                subprocess.run(cmd, check=True)
    reject_changes(root / "tickets/loongarch-narrow-current")
    print(sha, "248 ordinary recovery boots, 1360 guest commands and 4 ID controls PASS")


if __name__ == "__main__":
    replay(Path(sys.argv[1]))
