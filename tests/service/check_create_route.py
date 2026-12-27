"""Verify deliveries and writes on all three volumes, including a seed-only reboot."""
import csv
from pathlib import Path
import sys
import struct

from check_ext2_read_route import Ext2Image

out = Path(sys.argv[1])
with (out / "routes.csv").open() as table:
    rows = list(csv.DictReader(table))


def require(ok, message):
    if not ok:
        raise SystemExit(message)


require(len(rows) == 42, "expected 42 phases")
for dev, backend in enumerate(("xv6", "ext2", "fat32"), 1):
    serial = (out / f"kernel-route-{backend}-new.txt").read_text()
    main = serial.split("route PASS\n")[0]
    actors = main.split("route actors ")[1].splitlines()[0].split()
    app, fs, blk = actors
    inode, = set(line.split()[3] for line in main.splitlines()
                 if line.startswith(f"route inode {dev} "))
    for boot in ("new", "cold"):
        phases = {row["phase"]: row for row in rows if (row["backend"], row["boot"]) == (backend, boot)}
        read, eof = phases["read"], phases["eof"]
        expected = {1: "READ", 2: "4", 3: "5"}[dev]
        require(read["app_rc"] == "8" and read["fs_received"] == expected,
                f"{backend} {boot} missing eight-byte service read")
        require(eof["app_rc"] == "0" and not eof["fs_received"] and
                all(eof[k] == "0" for k in ("block_reads", "block_writes", "block_from_fs", "other_device_io")),
                f"{backend} {boot} unexpected EOF activity")
        if dev == 1 and boot == "new":
            overwrite = phases["overwrite"]
            require(overwrite["fs_received"] == "WRITE+ACK" and overwrite["app_rc"] == "4" and
                    int(overwrite["block_writes"]) > 0, "missing root overwrite or acknowledgment")
    tokens = set()
    for phase, op, size in [("create", 0x4607, 14), ("first-write", 0x4608, 8)]:
        label = f"{backend} {phase}"
        row, = [r for r in rows if (r["backend"], r["boot"], r["phase"]) == (backend, "new", phase)]
        parent = phase == "create" and dev != 1
        expected = ("8+" if parent else "") + ("15+" if phase == "create" else "") + str(op)
        require(row["fs_received"] == expected, f"{label} missing SVC_FS delivery")
        body, end = main.split(f"route begin {phase}\n")[1].split("route end ", 1)
        rc = end.splitlines()[0]
        require([row[k] for k in ("app_pid", "fs_pid", "blk_pid")] == actors and
                rc == row["app_rc"] and (int(rc) >= 0 if phase == "create" else rc == "8"),
                f"{label} bad application result or PID")
        lines = body.splitlines()
        token, = [line for line in lines if line.startswith("route token ")]
        require(int(token.split()[2]) >= 1 << 63 and token not in tokens, f"{label} bad token")
        tokens.add(token)
        requests = [line for line in lines if line.startswith("route fs ")]
        if parent:
            prefix = requests.pop(0).split()
            volume = int.from_bytes(b"\x01\x00rtmnt", "little")
            require(prefix[:6] == ["route", "fs", fs, app, "8", "1"] and len(prefix) == 8
                    and int(prefix[6]) >> 32 and int(prefix[7]) == volume,
                    f"{label} incorrect parent lookup")
        if phase == "create":
            check = requests.pop(0).split()
            parent_id = "1" if dev == 1 else "2"
            word = int.from_bytes(dev.to_bytes(2, "little") + b"rt.bin", "little")
            require(len(check) == 8 and check[:6] == ["route", "fs", fs, app, "15", parent_id]
                    and int(check[6]) >> 32 and int(check[6]) & 0xffffffff == (0 if dev == 3 else 1024)
                    and int(check[7]) == word and requests[0].split()[6] == parent_id,
                    f"{label} invalid uncached name check")
        req, = requests
        index = lines.index(req)
        number = req.split()[6]
        require(index > 0 and lines[index-1] == token and
                req == f"route fs {fs} {app} {op} {dev} {number} {size}" and
                (int(number) > 0 if phase == "create" else number == inode),
                f"{label} incorrect request")
        writes = [line for line in lines if line.startswith("route blk ") and line.split()[4] == "2"]
        require(len(writes) == int(row["block_writes"]) > 0 and row["other_device_io"] == "0"
                and int(row["block_from_fs"]) >= len(writes) and
                all(line.startswith(f"route blk {fs} {blk} 2 {dev} ") and line.endswith(" 1")
                    and lines.index(line) > index for line in writes),
                f"{label} missing or misattributed writes")
        if backend == "ext2" and phase == "first-write":
            volume = Ext2Image((out / "kernel-route-ext2-cold.ext2").read_bytes())
            target = volume.block_of(int(inode), 0)
            claim = f"route claim {fs} {token.split()[2]} {target}"
            bitmap, = struct.unpack_from("<I", volume.data, 2048)
            prefix = lines[index+1:lines.index(claim)] if claim in lines else None
            require(target and lines.count(claim) == 1 and
                    prefix in ([], [f"route blk {fs} {blk} 1 2 {bitmap} 1"]) and
                    lines.index(claim) > index and lines.index(claim) < lines.index(writes[0]) and
                    writes.count(f"route blk {fs} {blk} 2 2 {target} 1") == 1,
                    "expected a matching ext2 proposal and a single data-block write")
        print(f"{label} PASS, op {op}, PID {app} -> {fs} -> {blk}, device {dev}, writes {len(writes)}")
    for boot in ("seed-only", "seed-cold"):
        seed = (out / f"kernel-{backend}-{boot}.txt").read_text()
        require(f"route inode {dev} " in seed and "route begin read\nroute end 8\n" in seed
                and "route begin eof\nroute end 0\n" in seed and "route PASS\n" in seed,
                f"{backend} {boot} failed")
    print(f"{backend} seedDATA, EOF 0 before and after reboot")
