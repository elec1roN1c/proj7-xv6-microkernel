"""Replay the #20 serial logs and reject incomplete replacement evidence."""
from pathlib import Path
import unittest

from run import check_create_exits


class CreateExitTests(unittest.TestCase):
    def test_recorded_exits(self):
        evidence = Path(__file__).resolve().parents[1] / "evidence/proj7-b-create-first-write"
        for arch in ("riscv", "loongarch"):
            for dev, backend in enumerate(("xv6", "ext2", "fat32"), 1):
                log = evidence / arch / f"exit-{backend}-create-exit.txt"
                with self.subTest(arch=arch, backend=backend):
                    check_create_exits(log.read_text().splitlines(), dev, log)

    def test_wrong_mapped_read(self):
        evidence = Path(__file__).resolve().parents[1] / "evidence/proj7-b-create-first-write/riscv"
        for dev, backend in [(2, "ext2"), (3, "fat32")]:
            log = evidence / f"exit-{backend}-create-exit.txt"
            lines = log.read_text().splitlines()
            last = [line for line in lines if line.startswith("route fs ")][-1]
            with self.subTest(backend=backend), self.assertRaises(ValueError):
                lines[lines.index(last)] = last.rsplit(" ", 3)[0] + " 99999 0 8"
                check_create_exits(lines, dev, log)

    def test_inconsistent_handoffs(self):
        log = Path(__file__).resolve().parents[1] / (
            "evidence/proj7-b-create-first-write/riscv/exit-xv6-create-exit.txt")
        original = log.read_text()
        for old, new in [
            ("route fs 9 8 17927 1 1 14", "route fs 9 8 17927 1 91 14"),
            ("route fs 10 8 17928 1 47 8", "route fs 10 8 17928 1 48 8"),
            ("route inode 1 47\nroute begin read", "route inode 1 48\nroute begin read"),
            ("route inode 1 47\nroute begin read", "route begin read"),
            ("route fs 12 8 1 47 0 8", "route fs 12 8 1 48 0 8"),
            ("route fs 12 8 1 47 0 8", "route fs 12 8 1 47 17 8"),
            ("mutation replacement 6 9", ""),
            ("mutation replacement 9 10", "mutation replacement 9 11"),
            ("route fs 10 8 17928", "route fs 10 7 17928"),
            ("route fs 12 8 1 47 0 8", "route fs 11 8 1 47 0 8"),
            ("mutation replacement 11 12", "mutation replacement 11 6"),
        ]:
            with self.subTest(old=old, new=new):
                self.assertEqual(original.count(old), 1)
                with self.assertRaises(ValueError):
                    check_create_exits(original.replace(old, new).splitlines(), 1, log)


if __name__ == "__main__":
    unittest.main()
