"""Offline replay. Accept only the observed single-slot write and its complete evidence."""
from pathlib import Path
import re
import struct
import sys

from run import BSIZE, MAGIC, disk_state, require

WRITE, STATUS, ACK = 0x4602, 0x4603, 0x4604


def audit_log(log, nonces):
    require(not any(s in log for s in ("panic:", "kerneltrap", "joint FAIL")), "guest failure")
    prefix, start, tail = log.partition("joint app ")
    require(start and "joint file " not in prefix and "chain " not in prefix, "missing client or early cut")
    lines = [line for line in tail.splitlines() if line and line != "$ " and not line.startswith("svc: svcblock: ")]
    tokens = []

    def take(pattern):
        require(lines, f"missing {pattern}")
        line = lines.pop(0)
        hit = re.fullmatch(pattern, line)
        require(hit, f"expected {pattern}, got {line}")
        return tuple(map(int, hit.groups()))

    app, fs, old, ino = take(r"(\d+) fs (\d+) old (\d+) ino (\d+) target 1")
    req, write = take(rf"joint file {fs} {app} {WRITE} (\d+) 0 4 (\d+)")
    require(req >> 32 and req & 0xffffffff, "bad write identity")
    tokens.append(write)

    def block(pid, sender, number):
        token, = take(rf"joint block {pid} {sender} (\d+) 1 {number} 1")
        tokens.append(token)

    token, journal = take(rf"joint block {old} {fs} (\d+) 1 (\d+) 2")
    tokens.append(token)
    block(old, fs, journal - 1)
    token, data = take(rf"joint block {old} {fs} (\d+) 1 (\d+) 1")
    tokens.append(token)
    block(old, fs, 1)
    take("svc: joint parked post-kick before completion")
    require(len(nonces) == len(set(nonces)) == 2, "two fresh challenges required")
    answers = []
    for nonce in nonces:
        require(10000000 <= nonce < 100000000, "invalid challenge")
        take(str(nonce))
        answers.append(take(rf"joint alive (\d+) (\d+) {nonce} (\d+)"))
    controller, probe, count = answers[0]
    require(count and answers[1] == (controller, probe, count + 1), "probe did not advance")
    take("go")
    take(f"joint reset {old} status 0")
    new, = take(r"joint map (\d+)")
    take(f"joint ready {new}")
    block(new, fs, 1)
    block(new, fs, journal - 1)
    take(f"chain cut {fs} {WRITE} {req} {write} 4")
    take("go")
    pids = [fs]
    for op, outcome in ((STATUS, "cut"), (STATUS, "reply"), (ACK, "cut"), (ACK, "reply")):
        pid, token = take(rf"joint file (\d+) {app} {op} {req} 0 4 (\d+)")
        tokens.append(token)
        if op == STATUS:
            take(f"chain read {pid} 1 1 0")
        elif outcome == "cut":
            require(pid == pids[-1], "ACK not issued to the successful STATUS generation")
            block(new, pid, 1)
        if op == STATUS or outcome == "reply":
            pids.append(pid)
        take(f"chain {outcome} {pid} {op} {req} {token} 4")
        if outcome == "cut":
            take("go")
    take("joint write 4")
    take(f"joint alias DATA EOF block {new}")
    require(not lines, f"unexpected trailing events {lines}")
    ids = [app, controller, probe, old, new, *pids]
    require(min(ids) > 0 and len(set(ids)) == len(ids), "process generations overlap")
    require(tokens == sorted(set(tokens)) and all(t >> 63 == 1 for t in tokens), "bad IPC tokens")
    return dict(app=app, fs=pids, block=[old, new], probe=probe, req=req, ino=ino, data=data, log=journal-1)


def audit(out):
    row = audit_log((out / "run.log").read_text(), list(map(int, (out / "nonces.txt").read_text().split())))
    req, ino = row["req"], row["ino"]
    directory = out / "block.xv6"
    published, home, replay = disk_state(directory, ino)
    committed = (b"NEXTDATA", (MAGIC, 1, req, ino, 0, 4, 4))
    acked = (b"NEXTDATA", (MAGIC, 2, req, ino, 0, 4, 4))
    require(published == (row["data"], 1) and replay == committed, "journal and WRITE disagree")
    require(home in (committed, (b"NEXTDATA", (0,) * 7)), "invalid in-flight home state")
    raw = directory.read_bytes()
    require(len(raw) == 2000 * BSIZE and struct.unpack_from("<I", raw, BSIZE+20)[0] == row["log"],
            "bad partition length or journal address")
    for name in ("block", "final"):
        boot = (out / f"{name}-boot.log").read_text()
        require(boot.count("\njoint cold NEXTDATA EOF\n") == 1 and "FAIL" not in boot and
                "panic:" not in boot and "kerneltrap" not in boot, f"failed ordinary boot: {name}")
    # The two groups of root images must differ by precisely the receipt state byte.
    reference = bytearray(raw)
    start = row["log"]
    for i, target in enumerate(published, 1):
        src = (start + i) * BSIZE
        reference[target*BSIZE:(target+1)*BSIZE] = raw[src:src+BSIZE]
    struct.pack_into("<I", reference, start*BSIZE, 0)
    for expectation, stages in ((committed, ["block-boot", "write", "status"]),
                                (acked, ["ack", "final", "final-boot"])):
        reference[BSIZE + 64 + 4] = expectation[1][1]
        for stage in stages:
            path = out / f"{stage}.xv6"
            require(path.read_bytes() == reference and disk_state(path, ino) ==
                    ((), expectation, expectation), f"unexpected disk after {stage}")
    return row


if __name__ == "__main__":
    for folder in sys.argv[1:]:
        print(folder, audit(Path(folder)), "PASS")
