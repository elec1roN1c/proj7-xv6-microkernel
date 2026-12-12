"""Check the two-client QEMU blklogwrites stream from audit_stream.py."""
from collections import Counter
import gzip
from pathlib import Path
import struct
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def writes(path):
    with gzip.open(path, "rb") as stream:
        magic, version, entries, size = struct.unpack_from("<QQQI", stream.read(512))
        require((magic, version, size) == (0x6a736677736872, 1, 512), "unexpected format")
        for _ in range(entries):
            sector, count, flags = struct.unpack_from("<3Q", stream.read(size))
            if flags == 1 and not count:  # LoongArch flush, no payload
                continue
            require(flags == 0 and sector % 2 == 0 and count == 2, "expected a 1 KiB write")
            data = stream.read(1024)
            require(len(data) == 1024, "truncated write")
            yield sector // 2, data
        require(not any(stream.read()), "unaccounted write log data")


def audit(path):
    pages = {}
    tx = Counter()
    pending = None
    batch = []
    for block, data in writes(path):
        batch.append((block, data))
        if block == 2 and struct.unpack_from("<I", data)[0] == 0:
            written = dict(batch)
            if 1 in written:
                sb = written[1]
                magic, _, _, _, _, start, table, _ = struct.unpack_from("<8I", sb)
                require(magic == 0x10203040 and start == 2, "wrong journal layout")
                tag, state, req, ino, off, n, rc = struct.unpack_from("<IIQIIIi", sb, 64)
                require(tag == 0x31525746 and (n, rc) == (4, 4), "bad receipt")
                iblock = table + ino // 16
                addr = struct.unpack_from("<I", pages[iblock], (ino % 16) * 64 + 12)[0]
                if state == 1:
                    require(pending is None, "overlapping WRITE")
                    pending = (req, ino, off)
                    dest = [addr, iblock, 1] if iblock in written else [addr, 1]
                    if iblock in dest:
                        require(written[iblock] == pages[iblock], "inode block changed")
                else:
                    require(state == 2 and pending == (req, ino, off), "mismatched ACK")
                    pending = None
                    dest = [1]
                k = len(dest)
                require([b for b, _ in batch] == [*range(3, 3 + k), 2, *dest, 2],
                        "unexpected journal or home writes")
                require(struct.unpack_from(f"<{1+k}I", batch[k][1]) == (k, *dest),
                        "incorrect published destinations")
                for i in range(k):
                    require(batch[i][1] == batch[k + 1 + i][1], "journal differs from home")
                tx[state, k] += 1
            pages.update(batch)
            batch.clear()
    require(not batch and pending is None and tx[2, 1] == 256 and
            (tx[1, 2], tx[1, 3]) in ((0, 256), (256, 0)), "incomplete workload")
    print(path, "WRITE/3", tx[1, 3], "WRITE/2", tx[1, 2], "ACK/1", tx[2, 1],
          "block writes", sum((2 * k + 2) * count for (_, k), count in tx.items()))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: check_journal.py writes.bin.gz [...]")
    for name in sys.argv[1:]:
        audit(Path(name))
