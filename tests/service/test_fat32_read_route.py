"""Check the FAT32 observer against a real cold trace and altered copies."""
from pathlib import Path
from fat_snapshot import FatImage
import shutil
import subprocess
import sys
import tempfile

source = Path(sys.argv[1])
checker = Path(__file__).with_name("check_fat32_read_route.py")
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp)
    for name in ("cold.fat.gz", "cold.fat.sha256", "routes.csv"):
        shutil.copyfile(source / name, out / name)
    name = "kernel-route-fat32-cold.txt"
    lines = (source / name).read_text().splitlines()
    start = lines.index("route begin cross")

    def trial(label, changes, ok=False):
        altered = lines.copy()
        for delta, replacement in changes.items():
            altered[start + delta] = replacement
        (out / name).write_text("\n".join(altered) + "\n")
        run = subprocess.run([sys.executable, checker, out], capture_output=True, text=True)
        if (run.returncode == 0) != ok or "Traceback" in run.stderr:
            raise ValueError(f"{label}: {run.stdout} {run.stderr}")
        print(f"{label}: {'accepted' if ok else 'rejected'}")

    trial("original", {}, True)
    mount = lines.index("mount: fat32 on /rtmnt dev 3") - start
    probed = lines[start + mount - 1].startswith("route blk ")
    fat = mount - 1 if probed else 5
    if probed:
        tracked = FatImage(out / "cold.fat.gz").data[3:11] == b"P7XV6O01"
        boot = mount - 2 - tracked
        trial("missing volume request", {boot - 1: ""})
        trial("failed boot block", {boot: lines[start + boot][:-1] + "0"})
        if tracked:
            trial("missing orphan record", {boot + 1: ""})
            trial("wrong reserved block", {boot + 1: lines[start + boot + 1].replace(" 15 ", " 14 ")})
        trial("FAT read twice", {5: lines[start + fat] + "\n" + lines[start + 5]})
    for label, delta, field, value in [
            ("physical opcode", 1, 4, "3"), ("first cluster", 3, 5, "0"),
            ("offset", 3, 6, "0"), ("length", 3, 7, "1"),
            ("device", 4, 8, "2"), ("token reuse", 4, 9, lines[start + 2].split()[-1]),
            ("caller read FAT", fat, 2, lines[start + 1].split()[3]),
            ("wrong FAT block", fat, 6, "0"), ("wrong data block", 6 - probed, 6, "0"),
            ("failed read", 9 - probed, 7, "0")]:
        parts = lines[start + delta].split()
        parts[field] = value
        trial(label, {delta: " ".join(parts)})
    trial("missing FAT completion", {fat: ""})
    (out / "cold.fat.sha256").write_text("0" * 64)
    failed = subprocess.run([sys.executable, checker, out], capture_output=True, text=True)
    if failed.returncode == 0 or "FAT32 snapshot mismatch" not in failed.stderr:
        raise ValueError("snapshot hash mismatch went undetected")
    print("wrong snapshot: rejected")
