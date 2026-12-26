"""Self-test the offline verifier using disposable copies of one captured case."""
from pathlib import Path
import shutil
import sys
import tempfile

from audit import audit, root_file


def reject(case, reason):
    try:
        audit(case, "riscv", False)
    except ValueError as error:
        if reason in str(error):
            print("rejected", reason)
            return
        raise
    raise ValueError("accepted " + reason)


def test(source):
    audit(source, "riscv", False)
    with tempfile.TemporaryDirectory() as tmp:
        case = Path(tmp) / source.name
        shutil.copytree(source, case)
        log = case / "live.log"
        text = log.read_text()
        log.write_text(text.replace("replace 1 256 4 ", "replace 1 256 3 ", 1))
        reject(case, "unexpected replacement")
        log.write_text(text.replace("replace 1 512 3 ", "svc: sreplace 1 512 3 ", 1))
        reject(case, "replacement count")
        log.write_text(text)

        raw = case / "root.img"
        original = raw.read_bytes()
        for name, reason in (("steps", "action tape"), ("live1", "dev=1 step=0"),
                             ("cold3", "dev=3 reboot names, sizes or data differ")):
            block = root_file(original, name)[2][0]
            image = bytearray(original)
            image[block * 1024] ^= 1
            raw.write_bytes(image)
            reject(case, reason)
        raw.write_bytes(original)
        fat = case / "fat.sha256"
        fat.write_text("0" * 64)
        reject(case, "FAT32 snapshot mismatch")


if __name__ == "__main__":
    test(Path(sys.argv[1]))
