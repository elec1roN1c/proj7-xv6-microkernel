"""Negative checks on throwaway copies of one clean build. Run after inspect.sh."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

here = Path(__file__).resolve().parent


def exercise(src, arch, work):
    script = work / "tests/release/inspect.sh"
    script.parent.mkdir(parents=True)
    shutil.copyfile(here / "inspect.sh", script)
    disk = work / "src"
    (disk / "kernel").mkdir(parents=True)
    (disk / "user").mkdir()
    for name in ("kernel/kernel", "user/usertests.c", f".arch-{arch}"):
        shutil.copyfile(src / name, disk / name)
    for path in (src / "user").glob("_svc*.elf"):
        shutil.copyfile(path, disk / "user" / path.name)

    def check(error=None):
        proc = subprocess.run(["bash", script, arch], capture_output=True, text=True)
        if error is None:
            if proc.returncode:
                raise ValueError(proc.stderr)
        elif not proc.returncode or error not in proc.stderr:
            raise ValueError((error, proc.returncode, proc.stderr))
        print(arch, "rejected " + error if error else "clean build PASS")

    check()
    kernel = disk / "kernel/kernel"
    original = kernel.read_bytes()
    for path in sorted((disk / "user").glob("_svc*.elf")):
        image = path.read_bytes()
        pos = original.index(image)
        # Keep the correct sequence elsewhere. A byte search alone would pass.
        damaged = bytearray(original)
        damaged[pos + len(image) - 1] ^= 1
        kernel.write_bytes(damaged + image)
        check("bad embedded image: " + path.stem[1:])
    probe = disk / "user/_svcprobe.elf"
    payload = probe.read_bytes()
    for offset, size, message in [(18, 2, "wrong executable format or architecture"),
                                  (24, 8, "entry outside executable bytes")]:
        invalid = payload[:offset] + b"\xff"*size + payload[offset+size:]
        probe.write_bytes(invalid)
        kernel.write_bytes(original.replace(payload, invalid))
        check(message + ": svcprobe")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        exercise(Path(sys.argv[2]) if len(sys.argv) > 2 else here.parents[1] / "src",
                 sys.argv[1], Path(tmp))
