"""Check the oracle against real guest output and altered recovery events."""

from pathlib import Path
import re
import unittest

from run_pairread import check_pair


class PairReadTests(unittest.TestCase):
    def test_verified_guest_traces(self):
        root = Path(__file__).resolve().parents[1] / "evidence/proj7-a-pairread"
        for arch in ("riscv", "loongarch"):
            with self.subTest(arch=arch):
                ordinary = (root / arch / "ordinary.txt").read_text()
                check_pair(ordinary, False)
                with self.assertRaises(ValueError):
                    check_pair(ordinary, True)
                trace = (root / arch / "fault-1.txt").read_text()
                check_pair(trace, True)
                # The application success markers remain present in all three controls.
                no_queue = re.sub(r"^pairtrace: queued .*\n", "", trace, flags=re.M)
                cross_reply = re.sub(r"^(pairtrace: reply [^\n]*?ino=)\d+", r"\g<1>0",
                                     trace, count=1, flags=re.M)
                stale_offset = re.sub(r"^(pairtrace: recv [^\n]*?)off=4 ", r"\g<1>off=0 ",
                                      trace, count=1, flags=re.M)
                for changed in (no_queue, cross_reply, stale_offset):
                    self.assertNotEqual(trace, changed)
                    with self.assertRaises(ValueError):
                        check_pair(changed, True)


if __name__ == "__main__":
    unittest.main()
