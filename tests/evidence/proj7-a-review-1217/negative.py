"""Replay the mapread boundary log with one changed fact per run."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main(src):
    checker = Path(__file__).resolve().parents[2] / "integration/check_ext2_boundary.py"
    lines = (src / "cold.txt").read_text().splitlines(keepends=True)
    start = lines.index("mapread PASS\n")
    first = next(i for i, line in enumerate(lines[:start]) if line.startswith("audit io "))
    mapped = next(i for i, line in enumerate(lines[:start]) if line.startswith("audit map "))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name in ("ext2.img", "ext2.sha256"):
            shutil.copyfile(src / name, work / name)
        for label, pos, replacement, error in [
            ("missing cold completion", first, "", "missing cold data completion"),
            ("early mapping", mapped, lines[mapped].replace("274432", "274429"), "incorrect kernel map"),
            ("missing retained map", mapped, "", "incorrect kernel map"),
            ("wrong retained length", mapped+1, lines[mapped+1].replace(" 0 5 0\n", " 0 4 0\n"), "wrong request"),
            ("missing retained fetch", mapped+3, "", "wrong metadata or data fetch"),
        ]:
            broken = lines.copy()
            broken[pos] = replacement
            (work / "cold.txt").write_text("".join(broken))
            result = subprocess.run([sys.executable, checker, work], text=True, capture_output=True)
            if not result.returncode or error not in result.stderr:
                raise SystemExit(f"wrong outcome for {label}: {result}")
            print(label, "rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
