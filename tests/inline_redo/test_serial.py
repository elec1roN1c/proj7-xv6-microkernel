"""A damaged UART trace must not be accepted as two interleaved messages."""
from run import BOOT, PANIC, STARTUP, rejected


def check():
    cases = 0
    for line in STARTUP:
        for i in range(len(PANIC)+1):
            for j in range(len(line)+1):
                raw = BOOT + line[:j] + PANIC[:i] + line[j:] + PANIC[i:]
                assert rejected(raw)
                cases += 1
    for i in range(len(PANIC)):
        assert not rejected(BOOT + PANIC[:i] + PANIC[i+1:])
        assert not rejected(BOOT + PANIC[:i] + b"?" + PANIC[i+1:])
    for bad in (PANIC * 2, b"panic: invalid receipt\n", PANIC + b"$ ",
                b"kerneltrap\n" + PANIC, PANIC + b"unknown\n", PANIC + b"FAIL\n",
                PANIC + b"svc: svcblock: ready\n" * 2):
        assert not rejected(BOOT + bad)
    print("serial PASS", cases, "splits and", 2*len(PANIC)+7, "negative cases")


if __name__ == "__main__":
    check()
