"""Two user processes, one commit. Cut the service or power at durable boundaries."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from run_two_writers import (ACK, DATA, HERE, INITIAL, STATUS, WRITE, WINDOWS, audit,
                             build, exercise, reboot, request_id, send)
from run_slots import records, superblock
from journal.run import Guest, journal_header
from service.audit_root_write import MAGIC, check_disk, require


def probe(kernel):
    def patch(name, old, new):
        path = kernel / name
        text = path.read_text()
        require(text.count(old) == 1, old)
        path.write_text(text.replace(old, new))

    # Only in the test build: force contention without imposing a timer on
    # production writes. Shared aliases take the same path up to join_next.
    patch("file.c", "    release(&root_io.lock);\n    int ready = copyin", r'''    printf("pair queued %d %lu %lu\n", myproc()->pid, ticket, root_io.serving);
    release(&root_io.lock);
    int ready = copyin''')
    patch("file.c", "  struct write_offer *next = root_io.next;", '''
  static int once;
  if(!once && strncmp(myproc()->name, "twowrite", 16) == 0){
    once = 1;
    while(!root_io.next)
      sleep(&root_io, &root_io.lock);
  }
  struct write_offer *next = root_io.next;''')
    patch("file.c", "        root_io.next = &offer;", """        root_io.next = &offer;
      wakeup(&root_io);""")
    patch("log.c", "static void\ncommit()", r'''static void
batch_cut(char *stage)
{
  if(log.lh.n != 3 || log.lh.block[1] != 1)
    return;
  extern int consoleread(int, uint64, int);
  char cmd[2];
  printf("batch %s\n", stage);
  if(consoleread(0, (uint64)cmd, 2) != 2 || cmd[0] != 'g' || cmd[1] != '\n')
    panic("batch command");
}

static void
commit()''')
    patch("log.c", "    write_head();    // Write header", '''    batch_cut("staged");
    write_head();    // Write header''')
    patch("log.c", "    install_trans(0);", '''    batch_cut("published");
    install_trans(0);''')


def run(arch, work, case, cut):
    case.mkdir()
    disk = case / "disk.img"
    shutil.copyfile(work / "src/fs.img", disk)
    phases = ["before", "staged", "published", "commit", "ack", "second"]
    with Guest(arch, work / "src/kernel/kernel", disk, case / "run.log", cpus=3) as g:
        g.wait_for(b"\n$ ")
        pos = len(g.output)
        send(g, "twowrite separate")
        for phase in phases:
            if cut == "before" and phase in ("staged", "published", "commit"):
                continue
            power = phase in ("staged", "published")
            marker = "batch " + phase if power else "pair parked"
            g.wait_for((marker + "\n").encode(), pos)
            pos = len(g.output)
            if phase == cut:
                if power:
                    return
                shutil.copyfile(disk, case / "cut.img")
                send(g, "x")
                if phase in ("ack", "second"):
                    g.wait_for(b"pair parked\n", pos)
                    pos = len(g.output)
                    send(g, "g")
            else:
                send(g, "g")
        g.wait_for(b"\n$ ", pos)


def verify(arch, work, case, cut):
    log = (case / "run.log").read_text()
    start, = re.findall(r"^pair start (\d+) (\d+) (\d+) (\d+)$", log, re.M)
    pids, inos = list(map(int, start[::2])), list(map(int, start[1::2]))
    queued, = re.findall(r"^pair queued (\d+) (\d+) (\d+)$", log, re.M)
    waiter, ticket, serving = map(int, queued)
    require(ticket == serving + 1 and len(set(pids)) == len(set(inos)) == 2, start)
    i = pids.index(waiter)
    order = [1-i, i]
    ids = [request_id(j, False) for j in (1, 2)]
    sizes = [len(DATA[lane]) for lane in order]
    updated = [part + INITIAL[len(part):] for part in DATA]
    empty = ((0,)*7,)*2

    def slots(a, b):
        return tuple((MAGIC, state, ids[j], inos[order[j]], 0, sizes[j], sizes[j])
                     for j, state in enumerate((a, b)))

    def inspect(path, expected, cold=None):
        data = [INITIAL]*2 if expected == empty else updated
        require(records(superblock(path)) == expected, path)
        for ino, content in zip(inos, data):
            check_disk(path, ino, content, expected[0])
        if cold:
            inspect(reboot(arch, work / "normal", path, case, cold, data), expected)

    disk = case / "disk.img"
    if cut in ("staged", "published"):
        blocks, payloads = journal_header(disk)
        require(records(superblock(disk)) == empty and records(payloads[1]) == slots(1, 1), case)
        for index, lane in zip((0, 2), order):
            require(payloads[index][:12] == updated[lane], case)
        if cut == "staged":
            require(not blocks, case)
            inspect(disk, empty, "discard")
        else:
            require(len(set(blocks)) == len(blocks) == 3 and blocks[1] == 1, blocks)
            replay = reboot(arch, work / "normal", disk, case, "replay", updated)
            inspect(replay, slots(1, 1))
            inspect(reboot(arch, work / "normal", replay, case, "repeat", updated), slots(1, 1))
        return

    require("FAIL" not in log and log.endswith("pair offsets PASS\n$ "), case)
    results = "-1 -1" if cut == "before" else "4 3"
    require(re.findall(r"^pair result (.*)$", log, re.M) == [results], case)
    lines = [s for s in log.splitlines() if s.startswith(("pair rx ", "pair tx ", "pair exit "))]
    fs = int(lines[0].split()[2])
    tokens = set()

    def rpc(j, op, arg, result, stop=False):
        nonlocal fs
        require(len(lines) >= (1 if stop and cut == "before" else 2), f"missing RPC {op} for {ids[j]}")
        token = int(lines[0].split()[-1])
        require(fs > 0 and fs not in pids and token >> 63 == 1 and token not in tokens, case)
        tokens.add(token)
        fields = f"{fs} {pids[order[j]]} {op} {ids[j]} 0 {sizes[j]}"
        require(lines.pop(0) == f"pair rx {fields} {arg} {token}", fields)
        if not (stop and cut == "before"):
            require(lines.pop(0) == f"pair tx {fields} {result} {token}", fields)
        if stop:
            require(lines.pop(0) == f"pair exit {fs}", case)
            new = int(lines[0].split()[2])
            require(new != fs, case)
            fs = new

    rpc(0, WRITE, ids[1], sizes[0], cut in ("before", "commit"))
    for j, phase in enumerate(("ack", "second")):
        result = -2 if cut == "before" else sizes[j]
        if j or cut in ("before", "commit"):
            rpc(j, STATUS, 0, result)
        if cut == phase:
            rpc(j, ACK, result, result, True)
        rpc(j, ACK, result, result)
    require(not lines, lines)
    if cut != "ok":
        snapshot = dict(before=empty, commit=slots(1, 1), ack=slots(2, 1), second=slots(2, 2))
        inspect(case / "cut.img", snapshot[cut], "cut")
    inspect(disk, empty if cut == "before" else slots(2, 2), "final")

    # Reboot an independent copy of a real cut. Two new writers cannot
    # displace either pending ID, even if one slot can now be recycled.
    if cut in ("commit", "ack"):
        trial = case / "reuse.img"
        shutil.copyfile(case / "cut.img", trial)
        with Guest(arch, work / "normal", trial, case / "reuse.log", cpus=3) as g:
            g.wait_for(b"\n$ ")
            output = g.shell("twowrite reopen")
            result = b"-3 -3" if cut == "commit" else b"4 3"
            require(output.endswith(b"pair result " + result + b"\npair offsets PASS\n$ "), output)
        if cut == "commit":
            inspect(trial, slots(1, 1), "blocked")
        else:
            first, second = records(superblock(trial))
            require(second == slots(2, 1)[1], second)
            require(first in [(MAGIC, 2, request_id(4, False), ino, 0, n, n)
                              for ino, n in zip(inos, (4, 3))], first)
            data = [b"CCCC456789XY", b"DDD3456789XY"]
            cold = reboot(arch, work / "normal", trial, case, "reused", data)
            require(records(superblock(cold)) == (first, second), cold)
            for ino, content in zip(inos, data):
                check_disk(cold, ino, content, first)
        print(arch, "reuse-" + cut, "PASS", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    out = args.out.resolve()
    out.mkdir(parents=True)
    print(args.arch, sha, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(args.arch, sha, out, work, probe)
        for cut in ("ok", "before", "staged", "published", "commit", "ack", "second"):
            case = out / cut
            run(args.arch, work, case, cut)
            verify(args.arch, work, case, cut)
            print(args.arch, case.name, "PASS", flush=True)
        for target, window in [(0, "normal")] + [(i, w) for i in (1, 2) for w in WINDOWS]:
            case = out / f"shared-{target}-{window}"
            log = exercise(args.arch, work, case, "shared", target, window)
            audit(args.arch, work / "normal", case, "shared", target, window, log)
            require(records(superblock(case / "disk.img"))[1] == (0,)*7, case)
            print(args.arch, case.name, "PASS", flush=True)


if __name__ == "__main__":
    main()
