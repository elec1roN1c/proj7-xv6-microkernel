"""Use a fake make process so the real runner handles a pipe and a late error."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import time
import unittest

RUNNER = Path(__file__).with_name("run_qemu_case.py").resolve()


class CaseTests(unittest.TestCase):
    def exercise(self, body, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            make = Path(tmp, "make")
            make.write_text("#!/usr/bin/env python3\nimport time\n" + body + "\ntime.sleep(10)\n")
            make.chmod(0o755)
            commands = Path(tmp, "input")
            commands.touch()
            log = Path(tmp, "serial.log")
            env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"])
            with subprocess.Popen([sys.executable, RUNNER, "--case", "unit", "--xv6-dir", tmp,
                                   "--commands", commands, "--log", log, "--expect", "done",
                                   "--reject", "panic:", "--boot-wait", "0.1", *flags],
                                  stdout=subprocess.PIPE, env=env) as proc:
                for _ in range(100):
                    if log.exists() and b"done" in log.read_bytes():
                        break
                    time.sleep(.01)
                self.assertIsNone(proc.poll())
                self.assertIn(b"done", log.read_bytes())
                output, _ = proc.communicate(timeout=7)
                self.assertEqual(proc.returncode, 1)
                self.assertIn(b"Rejected output: panic:", output)
                self.assertEqual(log.read_bytes(), b"done\npanic: late\n")

    def test_late_rejection(self):
        self.exercise("print('done', flush=True)\ntime.sleep(.25)\nprint('panic: late', flush=True)")

    def test_reject_before_prompt(self):
        self.exercise("print('done\\npanic: late', flush=True)", "--prompt-wait", "--cmd-timeout", "60")


if __name__ == "__main__":
    unittest.main()
