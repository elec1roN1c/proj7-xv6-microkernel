"""Observe a committed xv6 transaction without changing the upstream driver."""
from contextlib import contextmanager
import json
import os
import re
import socket
import struct
import time

from baseline_compare.run import request
from fs_model.layout import root_allocation
from service.audit_root_write import require
from stream_write.audit import root_file

BS = 1024


def geometry(raw):
    magic, size, _, _, length, start, itable, _ = struct.unpack_from("<8I", raw, BS)
    require(magic == 0x10203040 and size == 2000 and 1 < start < itable < size
            and start + length == itable, "bad xv6 log geometry")
    return size * BS, start, length, itable


def recovery_target(raw):
    size, start, length, _ = geometry(raw)
    require(len(raw) == size, "short root volume")
    n, = struct.unpack_from("<I", raw, start * BS)
    require(0 < n < length, "missing or invalid committed transaction")
    dst = struct.unpack_from(f"<{n}I", raw, start * BS + 4)
    require(len(set(dst)) == n and all(b == 1 or start + length <= b < size // BS for b in dst),
            "invalid log destinations")
    expected = bytearray(raw)
    for i, block in enumerate(dst):
        off = (start + 1 + i) * BS
        expected[block*BS:(block+1)*BS] = raw[off:off+BS]
    # Block 1 also holds the durable write receipt, after the superblock.
    require(expected[BS:BS+32] == raw[BS:BS+32], "geometry changed during replay")
    changed = expected != raw
    struct.pack_into("<I", expected, start * BS, 0)
    return dst, expected, changed


@contextmanager
def pause_first_boot(src):
    """Only the first logstress boot is paused. The stock test kills it."""
    with socket.socket(socket.AF_UNIX) as vm:
        deadline = time.monotonic() + 10
        while True:
            try:
                vm.connect(str(src / "rev5.qmp"))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                require(time.monotonic() < deadline, "no initial QMP connection")
                time.sleep(0.01)
        vm.settimeout(3)
        with (src / "fs.img").open("rb") as disk:
            with vm.makefile("rwb", buffering=0) as stream:
                require("QMP" in json.loads(stream.readline()), "no QMP greeting")
                request(stream, "qmp_capabilities")
                before = stop_committed(stream, disk.fileno(), deadline)
            yield before, disk


def stop_committed(stream, fd, deadline):
    size, start, _, itable = geometry(os.pread(fd, 2*BS, 0))
    root, = struct.unpack("<I", os.pread(fd, 4, itable*BS + 64 + 12))
    # All six stock file names fit in the first directory block.
    while time.monotonic() < deadline:
        directory = struct.iter_unpack("<H14s", os.pread(fd, BS, root*BS))
        if any(ino and name.rstrip(b"\0") == b"f5" for ino, name in directory):
            break
        time.sleep(0.002)
    else:
        raise RuntimeError("logstress did not create f5")
    while time.monotonic() < deadline:
        if os.pread(fd, 4, start*BS) == bytes(4):
            time.sleep(0.0005)
            continue
        request(stream, "stop")
        require(request(stream, "query-status")["status"] == "paused", "VM still running")
        raw = os.pread(fd, size, 0)
        if raw[start*BS:start*BS+4] != bytes(4):
            _, expected, changed = recovery_target(raw)
            if changed and root_file(expected, "f5")[1]:
                return raw
        # The observed transaction finished while QEMU stopped. Try the next.
        request(stream, "cont")
    raise RuntimeError("no committed log at stop")


def check_cut(before, after, crash):
    blocks, expected, changed = recovery_target(before)
    require(changed and after == expected, "unexpected recovery image")
    root_allocation(after)
    ino, data, _ = root_file(after, "f5")
    require(data and data == b"6" * len(data), "bad recovered f5")
    require(re.search(rf"^f5\s+2\s+{ino}\s+{len(data)}$", crash, re.M), "f5 listing")
    tails = re.findall(r"^recovering tail (\d+) dst (\d+)$", crash, re.M)
    require(tails == [(str(i), str(b)) for i, b in enumerate(blocks)], "recovery trace")
    return blocks
