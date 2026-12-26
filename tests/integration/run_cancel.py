"""Cancel either application at either side of a paired ACK, then resume its alias."""
from argparse import ArgumentParser
from pathlib import Path
import json
import re
import socket
import subprocess
import tempfile

from run_pair import (ACK, ACK_PAIR, DATA, Guest, HERE, INITIAL, MAGIC, STATUS, WRITE,
                      build, check_disk, copy_disk, counters, journal_header, probe,
                      reboot, records, request, require, send, superblock)

CASES = ("leader-before", "leader-after", "waiter-before", "waiter-after")


def instrument(kernel):
    probe(kernel, True, True, True)

    def edit(file, old, new):
        path = kernel / file
        src = path.read_text()
        require(src.count(old) == 1, old)
        path.write_text(src.replace(old, new))

    edit("file.c", "    release(&root_io.lock);\n    int ready = copyin", """    extern int pair_waiter;
    pair_waiter = myproc()->pid;
    release(&root_io.lock);
    int ready = copyin""")
    edit("ipc.c", "int bad_target;", "int bad_target;\nint pair_waiter;")
    # Only the test build parks the registered service. When cancelling the
    # sender, wait for the host to observe IPC detachment before proceeding.
    edit("ipc.c", "    if(cmd[0] != 'g')", r'''    if(cmd[0] == 'l' || cmd[0] == 'w'){
      int leader = cmd[0] == 'l';
      int pid = leader ? m->sender : pair_waiter;
      printf("cancel %d %d\n", pid, reply);
      if(m->op != SVC_FILE_ACK_PAIR || pid <= 0 || kkill(pid) < 0)
        panic("cancel client");
      if(leader && (consoleread(0, (uint64)cmd, 2) != 2 || cmd[0] != 'g' || cmd[1] != '\n'))
        panic("cancel command");
      return;
    }
    if(cmd[0] != 'g')''')


def run(arch, work, case):
    case.mkdir()
    disk = case / "disk.img"
    copy_disk(work / "src/fs.img", disk)
    leader = case.name.startswith("leader")
    before = case.name.endswith("before")
    sock = work / "cancel.sock"
    sock.unlink(missing_ok=True)
    stats = {}
    with Guest(arch, work / "src/kernel/kernel", disk, case / "run.log", cpus=3, qmp=sock) as g, \
            socket.socket(socket.AF_UNIX) as client:
        g.wait_for(b"\n$ ")
        client.settimeout(5)
        client.connect(str(sock))
        with client.makefile("rwb", buffering=0) as stream:
            require("QMP" in json.loads(stream.readline()), case)
            request(stream, "qmp_capabilities")

            def snapshot(name):
                stats[name] = counters(stream)
                copy_disk(disk, case / (name + ".img"))

            def advance(cmd="g", marker="pair parked"):
                start = len(g.output)
                send(g, cmd)
                g.wait_for((marker + "\n").encode(), start)

            advance("twowrite cancel")
            for phase in ("staged", "published", "installed"):
                advance(marker="batch " + phase)
            advance()  # WRITE reply
            advance()  # ACK_PAIR delivery
            snapshot("pending")
            if not before:
                advance()  # ACK_PAIR reply
            pos = len(g.output)
            send(g, "l" if leader else "w")
            if leader:
                g.wait_for(b"pair done ", pos)
                advance()  # surviving client's independent ACK reply
                send(g, "g")
            elif before:
                g.wait_for(b"pair parked\n", pos)
                send(g, "g")
            g.wait_for(b"alias ready ", pos)
            snapshot("settled")
            advance("")  # parent first settles any retained leader decision
            if leader:
                advance()
            snapshot("resumed")  # new WRITE delivery
            advance()  # new WRITE reply
            advance()  # new ACK reply
            snapshot("done")
            advance(marker="pair offsets PASS")
            g.wait_for(b"\n$ ", pos)
    (case / "io.json").write_text(json.dumps(stats, indent=2) + "\n")


def verify(arch, normal, case, sector):
    leader, before = case.name.startswith("leader"), case.name.endswith("before")
    log = (case / "run.log").read_text()
    require("FAIL" not in log and log.endswith("pair offsets PASS\n$ "), case)
    start, = re.findall(r"^pair start (\d+) (\d+) (\d+) (\d+)$", log, re.M)
    pids, inos = list(map(int, start[::2])), list(map(int, start[1::2]))
    (waiter, ticket, serving), = re.findall(r"^pair queued (\d+) (\d+) (\d+)$", log, re.M)
    require(int(ticket) == int(serving) + 1 and len(set(inos)) == len(set(pids)) == 2, case)
    j = pids.index(int(waiter))
    i = 1-j
    victim = i if leader else j
    results = [len(s) for s in DATA]
    results[victim] = -1
    require(re.findall(r"^cancel (\d+) (\d+)$", log, re.M) == [(str(pids[victim]), str(int(not before)))]
            and f"pair result {results[0]} {results[1]}\n" in log, case)
    parent, = map(int, re.findall(r"^alias ready (\d+)$", log, re.M))
    ids = [0, 0]
    ids[i], ids[j] = (1 << 32)+1, (2 << 32)+1
    n = len(DATA[victim])
    done = [tuple(map(int, l.split()[2:])) for l in log.splitlines() if l.startswith("pair done ")]
    require(done == [(pids[i], -3 if leader else len(DATA[i]), len(DATA[i])),
                     (parent, 1, n+1)], done)
    expected = [(pids[i], WRITE, ids[i], 0, len(DATA[i]), ids[j]),
                (pids[i], ACK_PAIR, ids[i], 0, len(DATA[i]), ids[j])]
    if leader:
        expected.extend([(pids[j], STATUS, ids[j], 0, len(DATA[j]), 0),
                         (pids[j], ACK, ids[j], 0, len(DATA[j]), len(DATA[j])),
                         (parent, ACK, ids[i], 0, len(DATA[i]), len(DATA[i]))])
    expected.extend([(parent, WRITE, ids[victim]+1, n, 1, inos[victim]),
                     (parent, ACK, ids[victim]+1, n, 1, 1)])
    calls = [tuple(map(int, l.split()[3:])) for l in log.splitlines() if l.startswith("pair rx ")]
    require([c[:-1] for c in calls] == expected and len({c[-1] for c in calls}) == len(calls) and
            all(c[-1] >> 63 == 1 for c in calls), calls)

    def receipt(lane, state):
        count = len(DATA[lane])
        return (MAGIC, state, ids[lane], inos[lane], 0, count, count)

    new = (MAGIC, 2, ids[victim]+1, inos[victim], n, 1, 1)
    pending = case / "pending.img"
    require(records(superblock(pending)) == (receipt(i, 1), receipt(j, 1)) and
            len(journal_header(pending)[0]) == 3, pending)
    data = [s + INITIAL[len(s):] for s in DATA]
    width = 512 if sector else 1024
    stats = json.loads((case / "io.json").read_text())
    prev = stats["pending"]
    for phase, state, delta in (("settled", 1 if leader and before else 2, (1, 1024+width)),
                                ("resumed", 2, (1, width) if leader and before else (0, 0)),
                                ("done", 2, (6, 6144+width))):
        now = stats[phase]
        require(tuple(now[k]-prev[k] for k in ("wr_operations", "wr_bytes")) == delta, (phase, now, prev))
        prev = now
        if phase == "done":
            data[victim] = DATA[victim] + b"Z" + INITIAL[n+1:]
        first = new if phase == "done" else receipt(i, state)
        disk = case / (phase + ".img")
        require(records(superblock(disk)) == (first, receipt(j, 2)), disk)
        for ino, word in zip(inos, data):
            check_disk(disk, ino, word, first)
    cold = reboot(arch, normal, case / "disk.img", case, "cold", data)
    for disk in (case / "disk.img", cold):
        require(records(superblock(disk)) == (new, receipt(j, 2)), disk)
        for ino, word in zip(inos, data):
            check_disk(disk, ino, word, new)


if __name__ == "__main__":
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("arch", choices=("loongarch", "riscv"))
    ap.add_argument("candidate")
    ap.add_argument("out", type=Path)
    ap.add_argument("--sector-ack", action="store_true")
    args = ap.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    print(args.arch, sha)
    out = args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(args.arch, sha, out, work, instrument, args.sector_ack, True, True)
        for name in CASES:
            run(args.arch, work, out / name)
            verify(args.arch, work / "normal", out / name, args.sector_ack)
            print(args.arch, name, "PASS")
