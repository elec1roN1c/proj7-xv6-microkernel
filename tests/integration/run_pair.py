"""Two user processes, one commit. Cut the service or power at durable boundaries."""
import argparse
from contextlib import ExitStack
import json
import socket
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from run_two_writers import (ACK, DATA, HERE, INITIAL, STATUS, WRITE, WINDOWS, audit,
                             build, exercise, reboot, request_id, send)
from run_slots import records, superblock
from journal.run import Guest, copy_disk, journal_header
from baseline_compare.run import counters, request
from service.audit_root_write import MAGIC, check_disk, require

ACK_PAIR = 0x460f
FALLBACK = {"bad-offset": "p", "unread": "u"}


def probe(kernel, placement=False, joint_ack=False, fold_ack=False):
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
    install_trans(0);
    batch_cut("installed");''')

    # Arm one redo or sector ACK after the kick or just before reply.
    # The replacement service must finish the retry without another cut.
    patch("ipc.c", "static void\npair_event", """int redo_kick_pid;
int bad_target;
static int redo_exit;
static void
pair_event""")
    patch("ipc.c", "  if(!(m->token & IPC_TOKEN_KERNEL) ||", r'''  int redo = m->op == SVC_BLOCK_WRITE && m->args[2] == 3;
  int sector = 0;
#ifdef PROJ7_SECTOR_ACK
  sector = m->op == SVC_BLOCK_ACK && m->args[2] == 1;
#endif
  if((redo || sector) && myproc()->pid == svc_lookup(SVC_BLOCK)){
    printf("%s %s %d %lu %lu\n", redo ? "redo" : "sector", reply ? "tx" : "rx",
           myproc()->pid, m->token, m->args[1]);
    if(redo_exit == 'k' && !reply){
      redo_kick_pid = myproc()->pid;
      redo_exit = 0;
    } else if(redo_exit == 'r' && reply){
      redo_exit = 0;
      kexit(1);
    }
    return;
  }
  if(!(m->token & IPC_TOKEN_KERNEL) ||''')
    patch("ipc.c", "    if(cmd[0] != 'g')", """    if(cmd[0] == 'a' || cmd[0] == 'b'){
      bad_target = cmd[0];
      return;
    }
    if(cmd[0] == 'k' || cmd[0] == 'r'){
      redo_exit = cmd[0];
      return;
    }
    if(cmd[0] != 'g')""")
    if joint_ack:
        # Either the peer metadata is wrong, or delivery never recorded a
        # successful attachment read. Neither may produce a joint ACK.
        patch("ipc.c", "    if(cmd[0] != 'g')", """    if(cmd[0] == 'p' || cmd[0] == 'u'){
      bad_target = cmd[0];
      return;
    }
    if(cmd[0] != 'g')""")
        patch("fswrite.c", "      payload = &both;", """      extern int bad_target;
      if(bad_target == 'p')
        both.offset++;
      payload = &both;""")
        patch("fswrite.c", "  if(msg.op == SVC_FILE_ACK_PAIR){", r"""  if(msg.op == SVC_FILE_ACK_PAIR){
    extern int bad_target;
    if(bad_target)
      printf("joint attempted %d\n", bad_target);""")
        patch("ipc.c", "    if(result == 0)\n      e->transferred = 1;",
              """    if(result == 0 && !(bad_target == 'u' && e->msg.op == SVC_FILE_ACK_PAIR))
      e->transferred = 1;""")
        patch("ipc.c", "  int redo = m->op", r"""  if(reply && m->op == IPC_OP_ERROR &&
     (bad_target == 'p' || bad_target == 'u') && myproc()->pid == svc_lookup(SVC_FS))
    printf("pair rejected %lu\n", m->token);
  int redo = m->op""")
        patch("ipc.c", "m->op != SVC_FILE_ACK)", f"m->op != SVC_FILE_ACK && m->op != {ACK_PAIR})")
        patch("ipc.c", "(reply && m->op == SVC_FILE_ACK)",
              f"(reply && m->op == SVC_FILE_ACK) || m->op == {ACK_PAIR}")
        # Arm the block-service fault only after receiving the joint ACK.
        patch("ipc.c", "  int sector = 0;", f"""  int sector = m->op == SVC_BLOCK_WRITE &&
               (reply || m->args[0] == ROOTDEV) && m->args[1] == 1 && m->args[2] == {2 if fold_ack else 1};""")
    if fold_ack:
        patch("ipc.c", "m->op == SVC_BLOCK_ACK && m->args[2] == 1;",
              "m->op == SVC_BLOCK_ACK && m->args[2] == 3;")
        # Pause a genuine last close until the pair is installed. No sleep
        # duration or third writer contending for the root I/O gate is needed.
        patch("sysfile.c", "  myproc()->ofile[fd] = 0;\n  fileclose(f);", """
  extern void drain_wait(int);
  int orphan = f->type == FD_INODE && !f->ip->nlink &&
               strncmp(myproc()->name, "twowrite", 16) == 0;
  myproc()->ofile[fd] = 0;
  if(orphan)
    drain_wait(0);
  fileclose(f);
  if(orphan)
    drain_wait(2);""")
        patch("ipc.c", "    if(cmd[0] != 'g')", """    if(cmd[0] == 'i'){
      extern void drain_wait(int);
      drain_wait(1);
      return;
    }
    if(cmd[0] != 'g')""")
        patch("log.c", "static void\nbatch_cut", """static int draining;
void
drain_wait(int phase)
{
  acquire(&log.lock);
  if(phase){
    draining = phase;
    wakeup(&draining);
  }
  while(phase < 2 && draining == phase)
    sleep(&draining, &log.lock);
  release(&log.lock);
}

static void
batch_cut""")
        patch("log.c", "  if(log.lh.n != 3 || log.lh.block[1] != 1)", """  if(draining == 1 && stage[0] == 's')
    stage = "reuse";
  else if(log.lh.n != 3 || log.lh.block[1] != 1)""")
    if placement:
        patch("fswrite.c", "    msg.args[3] = request->partner;", r"""    extern int bad_target;
    uint first = target, second = target >> 32;
    printf("pair targets %u %u %d\n", first, second, bad_target);
    if(bad_target == 'a')
      target = second | (uint64)second << 32;
    if(bad_target == 'b')
      target = first | (uint64)first << 32;
    msg.args[3] = request->partner;""")
    patch("dev.c", "  s->inflight = 1;\n  release(&s->lock);", """  s->inflight = 1;
  release(&s->lock);
  extern int redo_kick_pid;
  if(p->pid == redo_kick_pid){
    redo_kick_pid = 0;
    kexit(1);
  }""")


def run(arch, work, case, cut, joint_ack=False, fold_ack=False):
    case.mkdir()
    disk = case / "disk.img"
    copy_disk(work / "src/fs.img", disk)
    phases = ["before", "staged", "published", "installed", "commit", "ack", "second"]
    bad = {"bad-first": "a", "bad-second": "b"}
    if cut in bad:
        phases = ["before", "declined", "ack", "second"]
    elif joint_ack and cut != "before":
        phases[-2:] = ["confirm", "confirmed"]
    if cut == "interleave":
        phases.insert(-1, "reuse")
    if cut in FALLBACK:
        phases[-1:] = ["ack", "second"]
    sock = work / "stats.sock" if cut in ("ok", "interleave") or cut in FALLBACK else None
    with ExitStack() as stack:
        g = stack.enter_context(Guest(arch, work / "src/kernel/kernel", disk, case / "run.log",
                                      cpus=3, qmp=sock))
        g.wait_for(b"\n$ ")
        if sock:
            client = stack.enter_context(socket.socket(socket.AF_UNIX))
            client.settimeout(5)
            client.connect(str(sock))
            stream = stack.enter_context(client.makefile("rwb", buffering=0))
            require("QMP" in json.loads(stream.readline()), case)
            request(stream, "qmp_capabilities")
            stats = {}
        pos = len(g.output)
        send(g, "twowrite drain" if cut == "interleave" else "twowrite separate")
        for phase in phases:
            if cut == "before" and phase in ("staged", "published", "installed", "commit"):
                continue
            power = phase in ("staged", "published", "installed", "reuse")
            marker = "batch " + phase if power else "pair parked"
            g.wait_for((marker + "\n").encode(), pos)
            pos = len(g.output)
            if sock:
                stats[phase] = counters(stream)
                if ((fold_ack and phase in ("confirm", "reuse", "confirmed")) or
                        (cut in FALLBACK and phase in ("confirm", "ack"))):
                    copy_disk(disk, case / (phase + ".img"))
            prefix = {"before": "", "commit": "ack1-", "ack": "ack2-", "confirm": "joint-"}.get(phase)
            if cut == "interleave" and phase == "confirm":
                send(g, "i")
            elif cut in FALLBACK and phase == "commit":
                send(g, FALLBACK[cut])
            elif cut in bad and phase == "before":
                copy_disk(disk, case / "seed.img")
                send(g, bad[cut])
            elif prefix is not None and cut in (prefix+"kick", prefix+"reply"):
                send(g, "k" if cut.endswith("kick") else "r")
            elif phase == cut:
                if power:
                    return
                copy_disk(disk, case / "cut.img")
                send(g, "x")
                resumes = {"ack": 1, "second": 1, "confirm": 1, "confirmed": 2}
                for _ in range(resumes.get(phase, 0)):
                    g.wait_for(b"pair parked\n", pos)
                    pos = len(g.output)
                    send(g, "g")
            else:
                send(g, "g")
        g.wait_for(b"\n$ ", pos)
    if sock:
        (case / "io.json").write_text(json.dumps(stats, indent=2) + "\n")


def verify(arch, work, case, cut, legacy=False, sector_ack=False, placement=False, joint_ack=False,
           fold_ack=False):
    normal = work / "normal" if work else None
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

    def inspect(path, expected, cold=None, pending=False):
        data = [INITIAL]*2 if expected == empty else updated
        require(records(superblock(path)) == expected, path)
        if pending:
            blocks, payloads = journal_header(path)
            require(len(set(blocks)) == len(blocks) == 3 and blocks[1] == 1, path)
            with path.open("rb") as f:
                for block, payload in zip(blocks, payloads):
                    f.seek(block * 1024)
                    require(f.read(1024) == payload, (path, block))
            require(payloads[0][:12] == updated[order[0]] and payloads[2][:12] == updated[order[1]], path)
        else:
            for ino, content in zip(inos, data):
                check_disk(path, ino, content, expected[0])
        if cold:
            inspect(reboot(arch, normal, path, case, cold, data), expected)

    disk = case / "disk.img"
    if cut in ("ok", "interleave") or cut in FALLBACK:
        stats = json.loads((case / "io.json").read_text())
        before = stats.pop("before")
        ack_bytes = 512 if sector_ack else 1024
        expected = [(3 if legacy else 1, 3072), (1, 1024), (3, 3072),
                    (1, 1024), (1, ack_bytes), (1, ack_bytes)]
        if joint_ack:
            phases = ["staged", "published", "installed", "commit", "confirm", "confirmed"]
            if cut == "interleave":
                phases.insert(-1, "reuse")
            if cut in FALLBACK:
                phases[-1:] = ["ack", "second"]
            require(list(stats) == phases, stats)
            expected[-2] = (0, 0)
        if fold_ack:
            expected[3] = (0, 0)
            expected[-1] = (1, 1024 + ack_bytes)
        if cut in FALLBACK:
            expected.append((1, ack_bytes))
            inspect(case / "confirm.img", slots(1, 1), "pending", fold_ack)
            inspect(case / "ack.img", slots(2, 1), "fallback")
        if cut == "interleave":
            # Drain before two fresh redo writes. Publish, install two blocks,
            # clear the second log, then issue a standalone receipt write.
            expected[-1:] = [(3, 3072), (5, 4096 + ack_bytes)]
        for (phase, after), (ops, size) in zip(stats.items(), expected, strict=True):
            delta = tuple(after[k]-before[k] for k in ("wr_operations", "wr_bytes"))
            require(delta == (ops, size), (phase, delta))
            print(arch, phase, delta)
            before = after

    def check_block(trace, label, block, fault):
        events = re.findall(rf"^{label} (rx|tx) (\d+) (\d+) (\d+)$", trace, re.M)
        expected = {"kick": ["rx", "rx", "tx"], "reply": ["rx", "tx", "rx", "tx"]}
        require([e[0] for e in events] == expected.get(fault, ["rx", "tx"]), events)
        require(all(int(e[2]) >> 63 == 1 and e[3] == block for e in events), events)
        require(events[-2][1:] == events[-1][1:], events)
        if fault in expected:
            require(events[0][1] != events[-1][1] and events[0][2] != events[-1][2], events)
            if fault == "reply":
                require(events[0][1:] == events[1][1:], events)

    # Seeding the files also emits three-block redo on page-batched kernels.
    # Keep every retry after the clients start, including before-reply exits.
    active = log.split("\npair start ", 1)[1]
    bad = {"bad-first": ord("a"), "bad-second": ord("b")}
    rejected = cut == "before" or cut in bad
    if placement and cut != "before":
        with disk.open("rb") as f:
            f.seek(1024 + 24)
            itable, = struct.unpack("<I", f.read(4))
            targets = []
            for lane in order:
                f.seek(itable * 1024 + inos[lane] * 64 + 12)
                targets.append(struct.unpack("<I", f.read(4))[0])
        require(0 < min(targets) and targets[0] != targets[1], targets)
        trace, = re.findall(r"^pair targets (\d+) (\d+) (\d+)$", active, re.M)
        require(list(map(int, trace)) == targets + [bad.get(cut, 0)], trace)
        if cut in bad:
            with (case / "seed.img").open("rb") as seed, disk.open("rb") as final:
                require(seed.read(2000*1024) == final.read(2000*1024), "rejected pair changed disk")
    if not legacy and not rejected:
        check_block(active, "redo", "3", cut)
    else:
        require("\nredo " not in active, case)
    if cut.startswith(("ack1-", "ack2-")):
        target, fault = cut.split("-")
        for j, rid in enumerate(ids, 1):
            # Only count attempts inside the matching file-service ACK.
            trace, = re.findall(rf"^pair rx \d+ \d+ {ACK} {rid} .*?\n(.*?)^pair tx \d+ \d+ {ACK} {rid} ",
                                log, re.M | re.S)
            check_block(trace, "sector", "1", fault if target == f"ack{j}" else None)
    if joint_ack and not rejected and cut not in FALLBACK and cut not in ("staged", "published", "installed"):
        start = re.search(rf"^pair rx \d+ \d+ {ACK_PAIR} ", active, re.M)
        require(start, case)
        fault = cut.split("-", 1)[1] if cut.startswith("joint-") else None
        if cut == "interleave":
            require("sector rx" not in active[start.start():], case)
        else:
            check_block(active[start.start():], "sector", "1", fault)

    if cut in ("staged", "published", "installed"):
        blocks, payloads = journal_header(disk)
        home = slots(1, 1) if cut == "installed" else empty
        require(records(superblock(disk)) == home and records(payloads[1]) == slots(1, 1), case)
        for index, lane in zip((0, 2), order):
            require(payloads[index][:12] == updated[lane], case)
        if cut == "staged":
            require(not blocks, case)
            inspect(disk, empty, "discard")
        else:
            require(len(set(blocks)) == len(blocks) == 3 and blocks[1] == 1, blocks)
            replay = reboot(arch, normal, disk, case, "replay", updated)
            inspect(replay, slots(1, 1))
            inspect(reboot(arch, normal, replay, case, "repeat", updated), slots(1, 1))
        return

    require("FAIL" not in log and log.endswith("pair offsets PASS\n$ "), case)
    results = "-1 -1" if rejected else "4 3"
    require(re.findall(r"^pair result (.*)$", log, re.M) == [results], case)
    lines = [s for s in log.splitlines() if s.startswith(("pair rx ", "pair tx ", "pair exit ", "pair rejected "))]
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
        if op == ACK_PAIR and cut in FALLBACK:
            require(lines.pop(0) == f"pair rejected {token}", case)
            return
        if not (stop and cut in ("before", "confirm")):
            require(lines.pop(0) == f"pair tx {fields} {result} {token}", fields)
        if stop:
            require(lines.pop(0) == f"pair exit {fs}", case)
            new = int(lines[0].split()[2])
            require(new != fs, case)
            fs = new

    rpc(0, WRITE, ids[1], -2 if rejected else sizes[0], cut in ("before", "commit"))
    if joint_ack and not rejected:
        if cut == "commit":
            rpc(0, STATUS, 0, sizes[0])
        if cut in ("confirm", "confirmed"):
            rpc(0, ACK_PAIR, ids[1], sizes[0], True)
        rpc(0, ACK_PAIR, ids[1], sizes[0])
        if cut in FALLBACK:
            attempts = re.findall(r"^joint attempted (\d+)$", active, re.M)
            require(attempts == ([str(ord("u"))] if cut == "unread" else []), attempts)
            rpc(0, ACK, sizes[0], sizes[0])
            rpc(1, STATUS, 0, sizes[1])
            rpc(1, ACK, sizes[1], sizes[1])
    else:
        for j, phase in enumerate(("ack", "second")):
            result = -2 if rejected else sizes[j]
            if j or cut in ("before", "commit"):
                rpc(j, STATUS, 0, result)
            if cut == phase:
                rpc(j, ACK, result, result, True)
            rpc(j, ACK, result, result)
    require(not lines, lines)
    snapshot = dict(before=empty, commit=slots(1, 1), ack=slots(2, 1), second=slots(2, 2),
                    confirm=slots(1, 1), confirmed=slots(2, 2))
    if cut in snapshot:
        inspect(case / "cut.img", snapshot[cut], "cut", fold_ack and cut in ("commit", "confirm"))
    inspect(disk, empty if rejected else slots(2, 2), "final")

    if cut == "interleave":
        before, staged, after = (case / (k + ".img") for k in ("confirm", "reuse", "confirmed"))
        retired, = map(int, re.findall(r"^retired inode (\d+)$", log, re.M))
        require(retired not in inos, retired)
        inspect(before, slots(1, 1), pending=True)
        inspect(staged, slots(1, 1), "reuse")
        inspect(after, slots(2, 2))
        itable, bmap = struct.unpack_from("<II", superblock(before), 24)
        def inode_and_bits(path):
            with path.open("rb") as f:
                f.seek(itable * 1024 + retired * 64)
                inode = f.read(64)
                f.seek(bmap * 1024)
                return inode, f.read(1024)
        old, bits = inode_and_bits(before)
        block, = struct.unpack_from("<I", old, 12)
        require(struct.unpack_from("<h", old)[0] == 2 and not any(old[6:8]) and
                bmap < block < 2000 and bits[block//8] & (1 << (block%8)), before)
        require(inode_and_bits(staged) == (old, bits), staged)
        expected = bytearray(bits)
        expected[block//8] ^= 1 << (block%8)
        blocks, payloads = journal_header(staged)
        require(not blocks and payloads[0] == expected and
                payloads[1][retired%16*64:retired%16*64+2] == b"\0\0", staged)
        for path in (case/"reuse-reboot.img", after, disk, case/"final-reboot.img"):
            freed, bitmap = inode_and_bits(path)
            require(not any(freed[:2]) and not any(freed[8:]) and bitmap == expected, path)
        print(arch, "previous log cleared before reuse, orphan reclaimed PASS")

    if fold_ack and cut == "ok":
        # The only differing sectors are the two receipt states and log count.
        # Reconstruct both possible partial completions from the actual writes.
        before, after = case / "confirm.img", case / "confirmed.img"
        inspect(before, slots(1, 1), "both-pending", True)
        inspect(after, slots(2, 2), "both-done")
        size = 2000 * 1024
        with before.open("rb") as a, after.open("rb") as b:
            left, right = a.read(size), b.read(size)
        require(len(left) == len(right) == size and
                [i for i, (a, b) in enumerate(zip(left, right)) if a != b] ==
                [1024+68, 1024+100, 2048], "unexpected folded write footprint")
        for label, offset in (("receipt-only", 1024), ("clear-only", 2048)):
            trial = case / (label + ".img")
            if normal:
                copy_disk(before, trial)
                with trial.open("r+b") as f:
                    f.seek(offset)
                    f.write(right[offset:offset+512])
            with trial.open("rb") as f:
                require(f.read(size) == left[:offset] + right[offset:offset+512] + left[offset+512:], label)
            recovered = reboot(arch, normal, trial, case, label, updated)
            inspect(recovered, slots(1, 1), label + "-repeat")
            print(arch, label, "recovered twice PASS")

    # Reboot an independent copy of a real cut. Two new writers cannot
    # displace either pending ID, even if one slot can now be recycled.
    if cut in ("commit", "ack"):
        trial = case / "reuse.img"
        if normal:
            copy_disk(case / "cut.img", trial)
            with Guest(arch, normal, trial, case / "reuse.log", cpus=3) as g:
                g.wait_for(b"\n$ ")
                output = g.shell("twowrite reopen")
        else:
            output = (case / "reuse.log").read_bytes()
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
            cold = reboot(arch, normal, trial, case, "reused", data)
            require(records(superblock(cold)) == (first, second), cold)
            for ino, content in zip(inos, data):
                check_disk(cold, ino, content, first)
        print(arch, "reuse-" + cut, "PASS", flush=True)


def scenarios(legacy, sector_ack, placement, joint_ack=False, fold_ack=False):
    cuts = ["ok", "before", "staged", "published", "installed", "commit", "ack", "second"]
    if joint_ack:
        cuts[-2:] = ["confirm", "confirmed", "joint-kick", "joint-reply"]
        cuts.extend(FALLBACK)
    if not legacy:
        cuts += ["kick", "reply"]
    if sector_ack and not joint_ack:
        cuts += ["ack1-kick", "ack1-reply", "ack2-kick", "ack2-reply"]
    if placement:
        cuts += ["bad-first", "bad-second"]
    if fold_ack:
        cuts += ["interleave"]
    return cuts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--legacy-redo", action="store_true", help="expect three separate redo writes")
    parser.add_argument("--sector-ack", action="store_true")
    parser.add_argument("--joint-ack", action="store_true")
    parser.add_argument("--fold-ack", action="store_true")
    parser.add_argument("--placement", action="store_true", help="verify both svcfs block choices and two false proposals")
    args = parser.parse_args()
    if args.fold_ack:
        args.joint_ack = True
    if args.joint_ack and args.legacy_redo:
        parser.error("joint ACK requires coalesced redo")
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], cwd=HERE, text=True).strip()
    out = args.out.resolve()
    out.mkdir(parents=True)
    print(args.arch, sha, flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(args.arch, sha, out, work, lambda k: probe(k, args.placement, args.joint_ack, args.fold_ack),
              args.sector_ack, args.joint_ack, args.fold_ack)
        for cut in scenarios(args.legacy_redo, args.sector_ack, args.placement, args.joint_ack, args.fold_ack):
            case = out / cut
            run(args.arch, work, case, cut, args.joint_ack, args.fold_ack)
            verify(args.arch, work, case, cut, args.legacy_redo, args.sector_ack, args.placement,
                   args.joint_ack, args.fold_ack)
            print(args.arch, case.name, "PASS", flush=True)
        for target, window in [(0, "normal")] + [(i, w) for i in (1, 2) for w in WINDOWS]:
            case = out / f"shared-{target}-{window}"
            log = exercise(args.arch, work, case, "shared", target, window)
            audit(args.arch, work / "normal", case, "shared", target, window, log)
            require(records(superblock(case / "disk.img"))[1] == (0,)*7, case)
            print(args.arch, case.name, "PASS", flush=True)


if __name__ == "__main__":
    main()
