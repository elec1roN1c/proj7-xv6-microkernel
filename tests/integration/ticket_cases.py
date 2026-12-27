"""Run and replay the public ticket client against stopped, byte-checked xv6 volumes."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import re
import socket
import struct

from run_two_writers import Guest, INITIAL, copy_disk, require
from run_slots import records, superblock
from baseline_compare.run import counters, request
from stream_write.audit import root_file

ROOT = 2000 * 1024
STATES = {1: "committed", 2: "acked", 3: "prepared"}
INIT = INITIAL + b"\n"


@contextmanager
def session(arch, kernel, disk, log):
    sock = disk.parent / "tickets.sock"
    sock.unlink(missing_ok=True)
    with Guest(arch, kernel, disk, log, cpus=3, qmp=sock) as g, socket.socket(socket.AF_UNIX) as conn:
        g.wait_for(b"\n$ ")
        conn.settimeout(5)
        conn.connect(str(sock))
        with conn.makefile("rwb", buffering=0) as stream:
            require("QMP" in json.loads(stream.readline()), log)
            request(stream, "qmp_capabilities")
            yield g, stream


def writes(a, b):
    return tuple(b[k]-a[k] for k in ("wr_operations", "wr_bytes", "flush_operations"))


class Proof:
    """Replay uses the same commands, assertions and parsers as collection."""
    def __init__(self, arch, out, kernel, sector):
        self.arch, self.out, self.kernel = arch, out, kernel
        self.width = 512 if sector else 1024
        self.images = out / "roots"
        if kernel:
            self.images.mkdir()
        self.vol = self.pristine = None
        self.count = self.boots = 0

    def snapshot(self, key=None):
        if self.kernel:
            with self.disk.open("rb") as f:
                raw = f.read(ROOT)
            key = hashlib.sha256(raw).hexdigest()
            path = self.images / (key + ".img")
            if not path.exists():
                path.write_bytes(raw)
        else:
            require(re.fullmatch("[0-9a-f]{64}", key), key)
            raw = (self.images / (key + ".img")).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == key, key)
        require(len(raw) == ROOT and raw[2048:2052] == bytes(4), key)
        self.vol = raw
        return key

    @contextmanager
    def boot(self, name, seed=None):
        log = self.out / (name + ".log")
        report = self.out / (name + ".json")
        previous = self.vol if seed is None else None
        with ExitStack() as stack:
            if self.kernel:
                self.disk = self.kernel.parent / "trial.img"
                if seed is not None:
                    copy_disk(seed, self.disk)
                self.g, self.stream = stack.enter_context(session(self.arch, self.kernel, self.disk, log))
                self.rows = []
                start = self.snapshot()
            else:
                saved = json.loads(report.read_text())
                self.rows = saved["steps"]
                start = self.snapshot(saved["start"])
                trace = log.read_text()
                require(trace.startswith("qemu-system-" + self.arch + "64 ") and "/normal -smp 3 " in trace and
                        "cache=directsync" in trace and "pair parked" not in trace and
                        "init: required svcfs ready" in trace and "panic:" not in trace, log)
                require(trace.endswith("\n$ " + "".join(r["serial"] for r in self.rows)), log)
            if seed is not None and seed.name == "fs.img":
                # init creates /console on the first boot of a clean mkfs image.
                previous = self.pristine
                self.pristine = self.vol
            elif seed is not None:
                with seed.open("rb") as f:
                    previous = bytearray(f.read(ROOT))
                count, = struct.unpack_from("<I", previous, 2048)
                require(count <= 3, (name, count))
                for i in range(count):
                    target, = struct.unpack_from("<I", previous, 2052 + 4*i)
                    previous[target*1024:(target+1)*1024] = previous[(3+i)*1024:(4+i)*1024]
                previous[2048:2052] = bytes(4)
            require(previous is None or previous == self.vol, (name, "changed across reboot"))
            self.last = None
            self.boots += 1
            yield
            if self.kernel:
                report.write_text(json.dumps(dict(start=start, steps=self.rows), indent=2) + "\n")
            else:
                require(not self.rows, (name, "extra command"))

    def cmd(self, cmd, end, cost=(0, 0)):
        prior = self.vol
        if self.kernel:
            a = counters(self.stream)
            text = self.g.shell(cmd).decode()
            b = counters(self.stream)
            row = dict(serial=text, before=a, after=b, root=self.snapshot())
            self.rows.append(row)
        else:
            row = self.rows.pop(0)
            text, a, b = row["serial"], row["before"], row["after"]
            self.snapshot(row["root"])
        require(text.startswith(cmd + "\n") and text.endswith(end + "\n$ ") and "FAIL" not in text,
                (cmd, text))
        require(writes(a, b) == (*cost, 0), (cmd, writes(a, b), cost))
        require(self.last is None or writes(self.last, a) == (0, 0, 0), (cmd, "unattributed write"))
        self.last = b
        if cost[0] == 0:
            require(prior == self.vol, (cmd, "unexpected change"))
        self.count += 1
        return text

    def check(self, name, content):
        ino, actual, _ = root_file(self.vol, name)
        require(actual == content, (name, actual, content))
        return ino

    def record(self, file, slot, label, pos, n, state, rid=None):
        sb = self.vol[1024:2048]
        high, inv, a, b = struct.unpack_from("<4I", sb, 128)
        pair = records(sb)
        if high:
            require(inv == high ^ 0xffffffff and all(r[2] >> 32 <= high for r in pair), pair)
        else:
            require(not (inv or a or b or label), pair)
        ino = root_file(self.vol, file)[0]
        r = pair[slot]
        require(r[2] >> 32 and r[2] & 0xffffffff and (rid is None or rid == r[2]) and
                (a, b)[slot] == label and r == (0x31525746, state, r[2], ino, pos, n, 0 if state == 3 else n),
                (file, label, r))
        return f"slot {slot} id {r[2]} client {label} ino {ino} off {pos} count {n} {STATES[state]} result {r[-1]}"

    def find(self, file, slot, label, pos, n, state, rid=None):
        line = self.record(file, slot, label, pos, n, state, rid)
        text = self.cmd("receipt list " + file, line)
        # Return the value printed by the normal guest, including the high word.
        return int(re.search(r"^slot \d id (\d+) ", text, re.M)[1])

    def reserve(self, file, slot, label, pos, n):
        cmd = f"receipt prepare {file} {label} {pos} {n}"
        text = self.cmd(cmd, "prepared result 0", (4, 4096))
        require(self.record(file, slot, label, pos, n, 3) in text, text)
        return int(re.search(r"^slot \d id (\d+) ", text, re.M)[1])

    def submit(self, file, rid, data):
        self.cmd(f"receipt submit {file} {rid} {data}", f"submitted {rid} result {len(data)}", (5, 6144))

    def ack(self, file, rid, n, slot, duplicate=False):
        prior = self.vol
        self.cmd(f"receipt ack {file} {rid}", f"acked {rid} result {n}",
                 (0, 0) if duplicate else (1, self.width))
        expected = bytearray(prior)
        expected[1024+68+32*slot] = 2
        require(self.vol == expected, (file, slot, "ack changed other bytes"))

    def replace(self):
        text = self.cmd("ticketcheck replace", "tickets PASS")
        switches = re.findall(r"^replaced (\d+) (\d+) (\d+)$", text, re.M)
        require([int(s[0]) for s in switches] == [4, 3] and all(a != b for _, a, b in switches), text)

    def late(self, file, slot, rid):
        self.cmd(f"ticketcheck late {file} {slot} {rid >> 32} {rid & 0xffffffff}", "tickets PASS")
        self.cmd(f"receipt ack {file} {rid}", "receipt: no matching id")


def handoff(p, name, specs, expected, first, seed=None):
    """Take ownership by normal FIND after a reboot, without preloading any old ID."""
    other = 1 - first
    file, slot, _, pos, n = specs[first]
    with p.boot(name, seed):
        ids = [p.find(*s, 1) for s in specs]
        require(ids[0] != ids[1], ids)
        for s, content in zip(specs, expected):
            p.check(s[0], content)
            p.cmd(f"ticketcheck guards {s[0]} {s[1]}", "tickets PASS")
        p.cmd("receipt prepare fresh 345 0 1", "receipt: cannot reserve, check list")
        p.ack(file, ids[first], n, slot)
        p.find(*specs[first], 2, ids[first])
        p.replace()
        p.ack(file, ids[first], n, slot, duplicate=True)
        p.find(*specs[other], 1, ids[other])
        # The reused file, range and slot all coincide with the old ticket.
        new = (file, slot, 177, pos, n)
        rid = p.reserve(*new)
        require(rid >> 32 > max(ids) >> 32, (ids, rid))
        p.submit(file, rid, "Z" * n)
        p.late(file, slot, ids[first])
    with p.boot(name + "-late"):
        p.late(file, slot, ids[first])
        p.find(*new, 1, rid)
        peer = specs[other]
        p.find(*peer, 1, ids[other])
        p.ack(peer[0], ids[other], peer[-1], peer[1])
        p.ack(file, rid, n, slot)
    with p.boot(name + "-done"):
        p.find(*new, 2, rid)
        p.find(*peer, 2, ids[other])
        data = expected[first]
        p.check(file, data[:pos] + b"Z" * n + data[pos+n:])
        p.check(peer[0], expected[other])
        p.check("fresh", INIT)
    return ids


def exercise(p, seed):
    specs = [("left", 0, 81, 2, 4), ("right", 1, 91, 7, 3)]
    for i in (0, 1):
        with p.boot(f"reserve{i}", seed):
            for name in ("left", "right", "fresh"):
                p.check(name, INIT)
                p.cmd("receipt list " + name, "no receipts")
            for args in ("0 2 4", "1 0 0", "1 11 3", "1 4294967295 2"):
                p.cmd("receipt prepare left " + args, "receipt: cannot reserve, check list")
            saved = [p.reserve(*s) for s in specs]
            p.cmd("ticketcheck guards left 0", "tickets PASS")
            p.cmd("receipt prepare left 81 3 4", "receipt: cannot reserve, check list")
        with p.boot(f"write{i}"):
            ids = [p.find(*s, 3) for s in specs]
            require(ids == saved, ids)
            p.cmd(f"receipt submit left {ids[0]} too", "receipt: wrong length")
            if i == 0:
                p.cmd("ticketcheck submit both", "tickets PASS", (10, 12288))
            else:
                p.cmd("ticketcheck submit same", "tickets PASS", (5, 6144))
                p.submit("right", ids[1], "xyz")
        ids = handoff(p, f"claim{i}", specs, [b"01ABCD6789XY\n", b"0123456xyzXY\n"], i)
        require(ids == saved, (ids, saved))
        print(p.arch, "prepare, concurrent submit, recover, ACK first slot", i, "PASS")

    with p.boot("cancel", seed):
        rid = p.reserve(*specs[0])
        p.cmd(f"receipt cancel left {rid}", f"cancelled {rid}", (4, 4096))
        p.cmd("receipt list left", "no receipts")
    with p.boot("retire"):
        new = p.reserve(*specs[0])
        require(new > rid, (rid, new))
        p.submit("left", new, "ABCD")
        p.late("left", 0, rid)
        p.ack("left", new, 4, 0)
        old = p.check("left", b"01ABCD6789XY\n")
        p.cmd("ticketcheck retire", "tickets PASS", (15, 16384))
        p.cmd("receipt list newborn", "no receipts")
        require(p.check("newborn", b"") == old, old)
    with p.boot("after-retire"):
        p.cmd("receipt list newborn", "no receipts")
        require(p.reserve("right", 0, 81, 2, 4) > new, "reissued retired key")
    print(p.arch, "cancel, retire and reuse inode PASS")


def pair_handoff(p, src, upgrade=False):
    """Recover ordinary paired write() too. These requests predate any new application."""
    from run_pair import run, verify
    case = p.out / ("upgrade/pair" if upgrade else "pair")
    if src:
        run(p.arch, src / "old" if upgrade else src, case, "ok", True, True)
    verify(p.arch, src, case, "ok", False, p.width == 512, True, True, True)
    sb = superblock(case / "confirm.img")
    require(sb[128:144] == (bytes(16) if upgrade else struct.pack("<4I", 2, 0xfffffffd, 0, 0)), case)
    pair = records(sb)
    for phase in (("confirm",) if upgrade else ("confirm", "receipt-only", "clear-only")):
        image = case / (phase + ".img")
        specs = [("left" if r[5] == 4 else "right", i, 0, 0, r[5]) for i, r in enumerate(pair)]
        expected = [b"AAAA456789XY" if r[5] == 4 else b"BBB3456789XY" for r in pair]
        for i in (0, 1):
            ids = handoff(p, ("old-" if upgrade else "") + f"{phase}{i}", specs, expected, i, image)
            require(ids == [r[2] for r in pair], (ids, pair))
        print(p.arch, "upgrade" if upgrade else "pair", phase, "claim both orders PASS")
    if src:
        for image in case.glob("*.img"):
            with image.open("r+b") as disk:
                disk.truncate(ROOT)


PHASES = ("staged", "published", "installed")


def capture(p, work, case):
    """Freeze inside real transactions, and discard svcfs replies on both sides of write."""
    from run_two_writers import send
    case.mkdir()
    disk = work / "fault.img"
    copy_disk(work / "src/fs.img", disk)
    stats = {}
    with session(p.arch, work / "src/kernel/kernel", disk, case / "run.log") as (g, stream):
        cursor = len(g.output)

        def wait(marker):
            nonlocal cursor
            g.wait_for(marker, cursor)
            text = g.output[cursor:].decode().replace("\r", "")
            cursor = len(g.output)
            return text

        def park(which, action):
            wait(b"pair parked\n")
            stats[which] = counters(stream)
            copy_disk(disk, case / (which + ".img"))
            send(g, action)

        def journal(which):
            for phase in PHASES:
                wait(f"batch {phase}\n".encode())
                copy_disk(disk, case / (which + "-" + phase + ".img"))
                send(g, "g")

        def reserve(name):
            send(g, "receipt prepare left 81 2 4")
            journal(name)
            return int(re.search(r"slot 0 id (\d+) client 81 ", wait(b"\n$ "))[1])

        old = reserve("prepare")
        send(g, f"receipt cancel left {old}")
        journal("cancel")
        require(f"cancelled {old}" in wait(b"\n$ "), case)
        rid = reserve("again")
        send(g, f"receipt submit left {rid} ABCD")
        park("before", "x")
        require("receipt: check list before retry" in wait(b"\n$ "), case)
        send(g, "receipt list left")
        require("prepared result 0" in wait(b"\n$ "), case)
        send(g, f"receipt submit left {rid} ABCD")
        park("retry", "g")
        journal("submit")
        park("commit", "x")
        require(f"submitted {rid} result 4" in wait(b"\n$ "), case)
        send(g, f"receipt ack left {rid}")
        park("acked", "x")
        park("duplicate", "g")
        require(f"acked {rid} result 4" in wait(b"\n$ "), case)
        send(g, "receipt list left")
        require("acked result 4" in wait(b"\n$ "), case)
    (case / "io.json").write_text(json.dumps(stats, indent=2) + "\n")


def cuts(p, work):
    from journal.run import journal_header
    case = p.out / "cuts"
    if work:
        capture(p, work, case)
    log = (case / "run.log").read_text()
    require(log.startswith("qemu-system-" + p.arch + "64 ") and "panic:" not in log and
            re.findall("^batch (.*)$", log, re.M) == list(PHASES) * 4, case)
    old, rid = map(int, re.findall(r"^slot 0 id (\d+) client 81 .* prepared result 0$", log, re.M)[:2])
    require((old, rid) == (4294967297, 8589934593) and f"cancelled {old}\n" in log, case)
    # First WRITE killed before commit, second killed after commit. Each
    # replacement must resolve it by STATUS. Only ACK may be retried directly.
    exits = list(map(int, re.findall(r"^pair exit (\d+)$", log, re.M)))
    rx = [tuple(map(int, r)) for r in re.findall(
        rf"^pair rx (\d+) (\d+) (1792[234]) {rid} 2 4 -?\d+ (\d+)$", log, re.M)]
    require(len(set(exits)) == 3 and [x[2] for x in rx] ==
            [17923, 17922, 17923, 17923, 17923, 17922, 17923, 17923, 17924, 17924, 17923] and
            all(x[3] < y[3] for x, y in zip(rx, rx[1:])), (exits, rx))
    for i, pid, result in zip((1, 5, 8), exits, (-2, 4, 4)):
        fs, app, op, token = rx[i+1]
        require(pid == rx[i][0] != fs and app == rx[i][1] and
                f"pair tx {fs} {app} {op} {rid} 2 4 {result} {token}\n" in log, case)
    stats = json.loads((case / "io.json").read_text())
    for a, b, n, size in (("before", "retry", 0, 0), ("retry", "commit", 5, 6144),
                          ("commit", "acked", 1, p.width), ("acked", "duplicate", 0, 0)):
        require(writes(stats[a], stats[b]) == (n, size, 0), (case, a, b))

    spec = ("left", 0, 81, 2, 4)
    expected = {"before": (rid, 3), "retry": (rid, 3), "commit": (rid, 1),
                "acked": (rid, 2), "duplicate": (rid, 2)}
    for operation, prior, after in (("prepare", (0, 0), (old, 3)), ("cancel", (old, 3), (0, 0)),
                                    ("again", (0, 0), (rid, 3)), ("submit", (rid, 3), (rid, 1))):
        payload = None
        for phase in PHASES:
            name = operation + "-" + phase
            blocks, data = journal_header(case / (name + ".img"))
            n = 2 if operation == "submit" else 1
            if phase == "staged":
                require(not blocks, name)
                payload = data[:n]
            else:
                require(len(blocks) == n and blocks[-1] == 1 and data == payload, name)
            expected[name] = prior if phase == "staged" else after
    require(set(x.stem for x in case.glob("*.img")) == set(expected), case)
    for name, (ticket, state) in expected.items():
        image = case / (name + ".img")
        with p.boot("cut-" + name, image):
            p.check("left", INIT if state in (0, 3) else b"01ABCD6789XY\n")
            p.check("right", INIT)
            if not state:
                p.cmd("receipt list left", "no receipts")
                fresh = p.reserve(*spec)
                require(name == "prepare-staged" or fresh > old, (name, fresh))
                continue
            p.find(*spec, state, ticket)
            if state == 3:
                p.submit("left", ticket, "ABCD")
                p.find(*spec, 1, ticket)
            else:
                p.cmd(f"receipt submit left {ticket} ZZZZ", "receipt: check list before retry")
            p.ack("left", ticket, 4, 0, duplicate=state == 2)
            p.check("left", b"01ABCD6789XY\n")
        if work:
            with image.open("r+b") as f:
                f.truncate(ROOT)
    print(p.arch, "journal boundaries and lost replies", len(expected), "PASS")


def same_inode(p, seed):
    a, b = ("left", 0, 81, 2, 4), ("left", 1, 91, 7, 3)
    with p.boot("same", seed):
        first, second = p.reserve(*a), p.reserve(*b)
        p.submit("left", second, "xyz")
        p.submit("left", first, "ABCD")
    with p.boot("same-claim"):
        lines = [p.record(*a, 1, first), p.record(*b, 1, second)]
        p.cmd("receipt list left", "\n".join(lines))
        p.cmd("ticketcheck filter", "tickets PASS")
        p.ack("left", first, 4, 0)
        p.cmd("ticketcheck ordinary", "tickets PASS", (6, 6144 + p.width))
        p.find(*b, 1, second)
        p.cmd(f"receipt ack left {first}", "receipt: no matching id")
    with p.boot("same-final"):
        rid = p.find("fresh", 0, 0, 0, 4, 2)
        require(rid > second > first, (first, second, rid))
        p.ack("left", second, 3, 1)
        p.check("left", b"01ABCD6xyzXY\n")
        p.check("fresh", b"next456789XY\n")
    print(p.arch, "two labels on one file, ordinary write reuses only ACKED PASS")


def malformed(p, scratch):
    """Change just the indicated field of a stopped seed. Never modify the evidence."""
    base = (p.out / "cuts/commit.img").read_bytes()
    for name, offset, data in (("check", 132, bytes(4)), ("regress", 128, struct.pack("<II", 1, 0xfffffffe)),
                               ("empty", 140, struct.pack("<I", 91)), ("result", 92, struct.pack("<I", 3)),
                               ("duplicate", 96, base[1088:1120])):
        bad = scratch / "bad.img"
        start = 1024 + offset
        bad.write_bytes(base[:start] + data + base[start+len(data):])
        with p.boot("bad-" + name, bad):
            p.cmd("receipt list left", "receipt: status unavailable")
            p.cmd("receipt prepare fresh 91 0 4", "receipt: cannot reserve, check list")
    print(p.arch, "malformed images refused PASS")
