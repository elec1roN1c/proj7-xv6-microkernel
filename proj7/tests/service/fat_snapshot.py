"""Read the stopped mkfat32 fixture independently of the guest's mapper."""
import gzip
import hashlib
import struct


def snapshot_fat(disk, path):
    with disk.open("rb") as stream:
        stream.seek((2000 + 4096) * 1024)
        data = stream.read(65536 * 1024)
    path.write_bytes(gzip.compress(data, compresslevel=1, mtime=0))
    path.with_suffix(".sha256").write_text(hashlib.sha256(data).hexdigest() + "\n")


class FatImage:
    def __init__(self, path):
        self.data = gzip.decompress(path.read_bytes())
        if (len(self.data) != 65536 * 1024 or
                hashlib.sha256(self.data).hexdigest() != path.with_suffix(".sha256").read_text().strip()):
            raise ValueError("FAT32 snapshot mismatch")
        bps, spc, reserved, copies = struct.unpack_from("<HBHB", self.data, 11)
        size, = struct.unpack_from("<I", self.data, 36)
        if (bps, spc, self.data[510:512]) != (512, 1, b"\x55\xaa"):
            raise ValueError("unexpected mkfat32 geometry")
        self.fat = reserved * bps
        self.start = self.fat + copies * size * bps

    def first(self, short_name):
        # The three small fixtures all live in the first root directory cluster.
        root, = struct.unpack_from("<I", self.data, 44)
        start = self.start + (root - 2) * 512
        for pos in range(start, start + 512, 32):
            if self.data[pos:pos+11].upper() == short_name.ljust(11):
                hi, lo = struct.unpack_from("<H4xH", self.data, pos + 20)
                return hi << 16 | lo
        raise ValueError(f"fixture absent: {short_name}")

    def locate(self, first, offset):
        cluster = first
        tables = set()
        seen = set()
        for i in range(offset // 512 + 1):
            if cluster in seen or not 2 <= cluster < 2 + (len(self.data) - self.start) // 512:
                raise ValueError("broken fixture chain")
            seen.add(cluster)
            if i == offset // 512:
                pos = self.start + (cluster - 2) * 512 + offset % 512
                return pos // 1024, pos % 1024, tables
            entry = self.fat + cluster * 4
            tables.add(entry // 1024)
            cluster = struct.unpack_from("<I", self.data, entry)[0] & 0x0fffffff
