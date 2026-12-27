"""Match the app's decisions to the nominated slots, service generations and edits."""
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from service.fat_snapshot import FatImage
from stream_write.audit import root_file, ext_file, fat_file


def check(ok, where):
    if not ok:
        raise ValueError(where)


def mixed(out):
    live = (out / "live.log").read_text()
    cold = (out / "reboot.log").read_text()
    fat = FatImage(out / "mix.fat.gz")
    data = [root_file((out / "mix.xv6").read_bytes(), "mixfile")[1],
            ext_file(out / "mix.ext2", "mixfile")[1],
            fat_file(fat, "mixfile")[1]]
    for path, raw in zip(("/", "/mnt", "/fat"), data):
        segment = live.split(f"$ mixed {path} live\n")[1].split("mixed /")[0]
        ready = re.findall(r"^mixed ready (\d+) inode (\d+)$", segment, re.M)
        check(len(ready) == len({p for p, _ in ready}) == 4 and
              len({ino for _, ino in ready}) == 1, segment)
        for text, mode in [(live, "live"), (cold, "reboot")]:
            check(text.count(f"mixed {path} {mode} PASS 4 x 3 x 1031\n") == 1, path)
        check(len(raw) == 12 * 1031, path)
        seq = [0] * 4
        for start in range(0, len(raw), 1031):
            record = raw[start:start+1031]
            client, index = record[:2]
            check(client < 4 and index == seq[client], (path, start))
            want = bytes((i * 31 + client * 47 + index * 59) % 251 for i in range(2, 1031))
            check(record[2:] == want, (path, start))
            seq[client] += 1
        check(seq == [3]*4, seq)
    print("mixed PASS: 4 concurrent opens per volume, 36 whole records verified on disk")
    return fat.data[3:11] == b"P7XV6O01"


def choices(out):
    log = (out / "choice.log").read_text()
    placed = (out / "slots.txt").exists()
    links = placed and "and links" in (out / "slots.txt").read_text()
    tokens = []
    for dev in (1, 2, 3):
        segment = log.split(f"$ nscase {dev} choice\n")[1].split("$ ")[0]
        lines = segment.splitlines()
        extra = 1 + (dev != 3) if links else 0
        check(len(lines) == (16 if placed else 12) + extra, lines)
        actor = re.fullmatch(rf"choice app {dev} (\d+) (\d+) (\d+) PASS", lines[-1])
        check(actor, lines[-1])
        app, directory, file = map(int, actor.groups())
        check(directory != file and min(directory, file) > 0, actor)
        for i, line in enumerate(lines[:-1]):
            label, *parts = line.split()
            vol, fs, pid, token, reads, step, proposal, applied = map(int, parts)
            check(label == "choice" and (vol, pid, step) == (dev, app, min(i, 14)) and fs > 0 and
                  fs != app and reads > 0 and 0 < proposal < 2**64, line)
            hit = (1 << 31) | file
            number = proposal & 0xffffffff
            location = proposal - number
            if i in (4, 6, 7, 8, 10):
                check(proposal == hit, line)
            else:
                check((number == 0 if i == 16 else 0 < number < 1 << 31) and
                      (location >> 63) == placed, line)
                if placed:
                    off = (location >> 32) & 0x7fffffff
                    check(off < 65536 and off % (16, 4, 32)[dev-1] == 0, line)
                else:
                    check(not location, line)
            if i == 0:
                check(number == directory, line)
            if i == 1:
                used = proposal
                check(number == file, line)
            if i:
                check(applied == [None, used, location | file, 0, hit, proposal | 1 << 32,
                                  used, hit ^ 1, 0, hit, hit, number, 1 << 63 | number,
                                  (used & ~0xffffffff) | number, 0xffffffe000000000 | number,
                                  1 << 63 | number, 1 << 63][i], line)
            check((proposal == applied) == (i in (0, 1, 4, 10)), line)
            tokens.append(token)
    check(tokens == sorted(set(tokens)) and all(t >> 63 == 1 for t in tokens), "choice tokens")
    print(f"choice PASS: 6 new IDs match fstat, {38 if links else 33 if placed else 21} invalid proposals refused, "
          "3 reopens and 3 truncates")


def audit(out):
    choices(out)
    tracked = mixed(out)
    raw = (out / "fault.log").read_text()
    for mode in ("normal", "fault", "cold"):
        text = (out / (mode + ".log")).read_text()
        check(not any(s in text for s in ("FAIL", "panic:", "kerneltrap")), mode)
        for dev in (1, 2, 3):
            check(text.count(f"\nnamespace {dev} {mode} PASS\n") == 1, mode)
            if mode == "normal":
                check(text.count(f"\ndetached {dev} -1 -1 -1 1 1\n") == 1, "detached cwd")
    tokens = []
    for dev in (1, 2, 3):
        body = raw.split(f"$ nscase {dev} fault\n")[1].split(f"namespace {dev} fault PASS\n")[0]
        events, ends, order = [], [], []
        for line in body.splitlines():
            if line.startswith("ns reply "):
                fs, app, op, token, volume, value, step = map(int, line.split()[2:])
                check(fs > 0 and app > 0 and fs != app and volume == dev, line)
                events.append((fs, app, op, value, step))
                order.append((op, step))
                tokens.append(token)
            elif line.startswith("ns end "):
                who, result, edits = map(int, line.split()[2:])
                if dev == 3 and order[-2:] == ["refused", "rollback"]:
                    check((who, result, edits) == (2, -1, 2), line)
                else:
                    check((result == -1 and edits == 0) or (result == 0 and edits > 0), line)
                ends.append((who, result))
                order.append(("end", result))
            elif line == "ns refused tombstone":
                order.append("refused")
            elif line == "ns orphan rollback 2 verified":
                order.append("rollback")
            else:
                raise ValueError(line)
        refused, passed = ("end", -1), ("end", 0)
        expected = [(11, 0), (10, 0), refused, (11, 1), refused, (11, 2), refused,
                    (11, 3), (11, 4), passed, (11, 0), (10, 1), refused, (11, 0), (10, 2),
                    refused, (11, 0), (10, 3), (10, 4)]
        if dev == 3:
            expected += ["refused"]
            if tracked:
                expected.append("rollback")
            expected += [refused, (11, 0), (10, 5)]
        check(order == expected + [passed], order)
        check(ends == [(2, -1), (1, -1), (1, -1), (1, 0)] +
              [(2, -1)] * (2 + (dev == 3)) + [(2, 0)], ends)
        pids = [e[0] for e in events]
        check(len(set(pids)) == 3 and len({e[1] for e in events}) == 1, pids)
        check(all((pids[i] != pids[i+1]) == (e[-1] == 3) for i, e in enumerate(events[:-1])), pids)
        slots = {e[3] for e in events if e[2] == 11 and e[4]}
        check(len(slots) == 1 and all(e[3] == int(bool(e[4])) for e in events if e[2] == 10), events)
        slot = slots.pop()
        check(slot >> 32 and (slot & 0xffffffff) == (2240 if dev == 3 else 1120), slot)
    check(tokens == sorted(set(tokens)) and all(t >> 63 == 1 for t in tokens), "tokens")
    print("namespace PASS: 3 late entries, 6 service exits, 12 invalid replies, 1 refused FAT tombstone")


if __name__ == "__main__":
    for folder in sys.argv[1:]:
        audit(Path(folder))
