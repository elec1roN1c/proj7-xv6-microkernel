"""SMP output can finish before or after the last shell prompt."""
import unittest

from run_qemu_case import prompt_complete

KEEP = "bigfile: ok (1048576 bytes, keep)"
DONE = KEEP.encode() + b"\n"
FULL = b"bigfile: ok (1048576 bytes, full)\n"
START = b"bigfile /fat/a keep &\n$ bigfile /fat/b keep &\n$ bigfile /fat/solo\n"


class PromptTest(unittest.TestCase):
    def test_completion_orders(self):
        for n in range(3):
            trace = START + n * DONE + FULL + b"$ " + (2 - n) * DONE
            self.assertTrue(prompt_complete(trace, 2, KEEP))

    def test_missing_or_extra(self):
        for suffix in (2 * DONE, FULL + b"$ ", FULL + b"$ " + DONE,
                       2 * DONE + FULL, FULL + b"$ " + 3 * DONE):
            self.assertFalse(prompt_complete(START + suffix, 2, KEEP))

    def test_normal_prompt(self):
        self.assertTrue(prompt_complete(FULL + b"$ ", 0, KEEP))
        self.assertFalse(prompt_complete(b"$ " + DONE, 0, KEEP))
        self.assertFalse(prompt_complete(START + FULL + b"$ " + DONE, 2, None))


if __name__ == "__main__":
    unittest.main()
