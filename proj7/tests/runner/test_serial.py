"""Exercise the usertests runner with a real pipe and a fake guest."""
import io
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "src/test-xv6.py"
with patch.object(sys, "argv", [str(SCRIPT), "usertests"]):
    QEMU = runpy.run_path(str(SCRIPT))["QEMU"]


class SerialTests(unittest.TestCase):
    def monitor(self, body, *, ok=False, timeout=2):
        q = QEMU.__new__(QEMU)
        q.outbytes = bytearray()
        q.proc = subprocess.Popen([sys.executable, "-uc", body], stdout=subprocess.PIPE,
                                  start_new_session=True)
        output = io.BytesIO()
        old = Path.cwd()
        try:
            with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "stdout", io.TextIOWrapper(output)):
                os.chdir(tmp)
                if ok:
                    q.monitor(b"ALL TESTS PASSED", timeout)
                    self.assertEqual(output.getvalue(), q.outbytes)
                    self.assertFalse(Path("test-xv6.out").exists())
                else:
                    with self.assertRaises(SystemExit) as ex:
                        q.monitor(b"ALL TESTS PASSED", timeout)
                    self.assertEqual(ex.exception.code, 1)
                    self.assertEqual(Path("test-xv6.out").read_bytes(), q.outbytes)
                    self.assertIsNotNone(q.proc.poll())
                os.chdir(old)
        finally:
            os.chdir(old)
            q.stop()
            q.proc.stdout.close()
        return bytes(q.outbytes)

    def test_incremental(self):
        stream = self.monitor("import time; print('test a: OK\\nALL TESTS ',end='');"
                              "time.sleep(.05);print('PASSED\\r')", ok=True)
        self.assertEqual(stream, b"test a: OK\nALL TESTS PASSED\r\n")

    def test_quiet_timeout(self):
        begin = time.monotonic()
        self.monitor("import time; time.sleep(10)", timeout=.2)
        self.assertLess(time.monotonic() - begin, 3)

    def test_no_verdict(self):
        for msg in ("test sharedfd: ", "ALL TESTS PASSED-extra\n", "ALL TESTS PASSED",
                    "panic: test\nALL TESTS PASSED\n", "SOME TESTS FAILED\n"):
            with self.subTest(msg=msg):
                self.monitor(f"print({msg!r}, end='')")


if __name__ == "__main__":
    unittest.main()
