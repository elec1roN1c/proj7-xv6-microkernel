"""Finite file names, distinct open descriptions, and byte-exact replies."""
from collections import Counter
from dataclasses import dataclass
from random import Random
from struct import Struct

STEP = Struct("<cBBxI")
RESULT = Struct("<i")
SLOTS = 6
NAMES = 6
STEPS = 1024
SEEDS = (7349, 14029, 32817)


@dataclass
class Handle:
    data: bytearray
    flags: str
    pos: int = 0


class Model:
    def __init__(self, dev):
        self.dev = dev
        self.files = {}
        self.fd = {}
        self.count = Counter()

    def apply(self, index, op, a, b, n):
        self.count[op] += 1
        if op in "cto":
            assert a not in self.fd
            if op == "o" and b not in self.files:
                return -1, b""
            data = self.files.setdefault(b, bytearray())
            if op == "t":
                data.clear()
            self.fd[a] = Handle(data, op)
        elif op == "u":
            if a not in self.files:
                return -1, b""
            del self.files[a]
        elif op == "h":
            if self.dev == 3 or a not in self.files or b in self.files:
                return -1, b""
            self.files[b] = self.files[a]
        elif op == "d":
            assert b not in self.fd
            self.fd[b] = self.fd[a]
        elif op == "x":
            del self.fd[a]
        elif op == "s":
            return len(self.fd[a].data), b""
        elif op in "rw":
            f = self.fd[a]
            if op == "r":
                chunk = bytes(f.data[f.pos:f.pos+n])
                f.pos += len(chunk)
                return len(chunk), chunk
            # A different open may have truncated the file. xv6 writei
            # rejects gaps; the BUAA ext2 and FAT32 backends extend them.
            if f.flags == "o" or (self.dev == 1 and f.pos > len(f.data)):
                return -1, b""
            if f.pos > len(f.data):
                f.data.extend(bytes(f.pos - len(f.data)))
            f.data[f.pos:f.pos+n] = bytes((31 * index + 17 * i + self.dev) % 251 for i in range(n))
            f.pos += n
            return n, b""
        else:
            raise ValueError(op)
        return 0, b""


def plan(seed):
    # Only open read-only names guaranteed present on all three file systems.
    # Hard links do not establish this property because FAT32 rejects them.
    rng = Random(seed)
    slots, known = set(), set()
    rows = []
    for i in range(STEPS):
        free = sorted(set(range(SLOTS)) - slots)
        if not slots:
            op = "c"
        else:
            op = rng.choice("wwwwwwrrrrssxxxuh" + ("cccctdd" if free else "") +
                            ("o" if known and free else ""))
        a = rng.choice(sorted(slots)) if slots else 0
        b, size = 0, 0
        if op in "cto":
            a = rng.choice(free)
            b = rng.choice(sorted(known)) if op == "o" else rng.randrange(NAMES)
            known.add(b)
            slots.add(a)
        elif op == "d":
            b = rng.choice(free)
            slots.add(b)
        elif op == "x":
            slots.remove(a)
        elif op in "uh":
            a, b = rng.randrange(NAMES), rng.randrange(NAMES)
            if op == "u":
                known.discard(a)
        elif op in "rw":
            size = rng.choice((1, 4, 7, 37, 127, 511, 513, 1023, 1024, 1031, 1537))
        rows.append(STEP.pack(op.encode(), a, b, size))
    return b"".join(rows)
