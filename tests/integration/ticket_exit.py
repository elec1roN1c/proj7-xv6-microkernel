"""Interrupt owners and slot reuse at controlled boundaries, then boot the production kernel."""
import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile

from run_tickets import WIDE, build, build_probe
from run_two_writers import ACK, WRITE, copy_disk, require, send
from ticket_cases import PHASES, Proof, counters, records, session, superblock, writes


def owner_probe(arch, work, flags, out):
    """Use the existing service stops. No added opcode, helper process or production hook."""
    build_probe(arch, work, flags, out)
    src = work / "src"

    def edit(file, old, new):
        f = src / "kernel" / file
        text = f.read_text()
        require(text.count(old) == 1, old)
        f.write_text(text.replace(old, new))

    edit("ipc.c", "static void\npair_event", r'''int ticket_victim;
void
lose_owner(int pid)
{
  char command[2];
  printf("owner stopping %d\n", pid);
  if(kkill(pid) < 0 || consoleread(0, (uint64)command, 2) != 2 || command[0] != 'g')
    panic("owner cut");
}

static void
pair_event''')
    edit("ipc.c", "    if(cmd[0] != 'g')", """    if(cmd[0] == 't'){
      ticket_victim = m->sender;
      return;
    }
    if(cmd[0] == 'c'){
      lose_owner(m->sender);
      return;
    }
    if(cmd[0] != 'g')""")
    edit("ipc.c", "  own->data = 0;\n  release(&ipclock);", r'''  own->data = 0;
  release(&ipclock);
  if(killed(p))
    printf("owner detached %d %d\n", p->pid, msg->op);''')
    edit("fswrite.c", "  int result = size ? commit_write", """  extern int ticket_victim;
  extern void lose_owner(int);
  if(size && ticket_victim == request->caller)
    lose_owner(ticket_victim);
  int result = size ? commit_write""")
    with (out / "owner.build.log").open("wb") as f:
        subprocess.run(["make", "-j4", "ARCH=" + arch, "CPPFLAGS=" + flags, "kernel/kernel"],
                       cwd=src, stdout=f, stderr=subprocess.STDOUT, check=True)


def stop(p, work, source, cut, command):
    image = p.out / (cut + ".img")
    log = p.out / (cut + ".serial")
    stats = p.out / (cut + ".stats")
    if work:
        copy_disk(source, image)
        # Before admission and after the result, leave svcfs parked until reboot.
        # Inside admission the sender must detach but cannot exit until commit is done.
        with session(p.arch, work / "src/kernel/kernel", image, log) as (g, stream):
            def step(line, marker):
                cursor = len(g.output)
                send(g, line)
                g.wait_for(marker, cursor)
                return cursor

            initial = counters(stream)
            step(command, b"pair parked\n")
            if cut in ("active", "commit"):
                if cut == "active":
                    step("t", b"owner detached ")
                    require(b"\n$ " not in g.output.split(b"owner stopping ")[-1], cut)
                for phase in PHASES:
                    step("g", f"batch {phase}\n".encode())
                if cut == "active":
                    step("g", b"\n$ ")
                else:
                    step("g", b"pair parked\n")
            if cut != "active":
                step("c", b"\n$ ")
            stats.write_text(json.dumps([initial, counters(stream)]) + "\n")
    text = log.read_text()
    op = ACK if cut == "ack" else WRITE
    app, = re.findall(rf"^pair rx \d+ (\d+) {op} ", text, re.M)
    require(f"$ {command}\n" in text and text.count("owner stopping ") == 1 and
            f"owner stopping {app}\n" in text and f"owner detached {app} {op}\n" in text and
            "panic:" not in text and "\n$ " in text.split("owner detached ")[-1], log)
    planned = list(PHASES) if cut in ("active", "commit") else []
    require(re.findall(r"^batch (\w+)$", text, re.M) == planned and
            not re.search(r"^(?:submitted|acked|receipt:) ", text, re.M), log)
    if cut in ("commit", "ack"):
        reply, = re.findall(rf"^pair tx \d+ {app} {op} \d+ 2 4 4 \d+$", text, re.M)
        require(text.index(reply) < text.index("owner stopping"), log)
    if cut == "active":
        require(text.index("owner detached") < text.index("batch staged") < text.index("batch installed") <
                text.rindex("\n$ "), log)
    expected = {"before": (0, 0), "active": (5, 6144), "commit": (5, 6144), "ack": (1, p.width)}
    require(writes(*json.loads(stats.read_text())) == (*expected[cut], 0), stats)
    return image


def capture_reuse(arch, work, case, seed, commands):
    case.mkdir()
    disk = work / "reuse.img"
    copy_disk(seed, disk)
    with session(arch, work / "src/kernel/kernel", disk, case / "run.log") as (g, stream):
        cursor = len(g.output)
        stats = [counters(stream)]

        def wait(marker):
            nonlocal cursor
            g.wait_for(marker, cursor)
            cursor = len(g.output)

        for op, cmd in commands.items():
            send(g, cmd)
            if op == "submit":
                wait(b"pair parked\n")
                send(g, "g")
            for phase in PHASES:
                wait(f"batch {phase}\n".encode())
                copy_disk(disk, case / f"{op}-{phase}.img")
                send(g, "g")
            if op == "submit":
                wait(b"pair parked\n")
                send(g, "g")
            wait(b"\n$ ")
            stats.append(counters(stream))
    (case / "io.json").write_text(json.dumps(stats) + "\n")


def reuse(p, source, work, slot):
    # Use an independent, uninterrupted run as the oracle, including the
    # stale log payloads that survive a normal header clear.
    steps = json.loads((source / f"claim{slot}.json").read_text())["steps"]
    specs = [("left", 0, 81, 2, 4), ("right", 1, 91, 7, 3)]
    file, _, _, pos, n = specs[slot]
    other = specs[1 - slot]
    old = (slot + 1) * (1 << 32) + 1
    new = (3 << 32) + 1
    peer = (2 - slot) * (1 << 32) + 1
    commands = {"prepare": f"receipt prepare {file} 177 {pos} {n}",
                "submit": f"receipt submit {file} {new} " + "Z" * n}
    i, = [j for j, row in enumerate(steps) if row["serial"].startswith(commands["prepare"] + "\n")]
    require(steps[i + 1]["serial"].startswith(commands["submit"] + "\n"), file)
    paths = [source / "roots" / (row["root"] + ".img") for row in steps[i - 1:i + 2]]
    before, prepared, committed = [f.read_bytes() for f in paths]
    case = p.out / file
    if work:
        capture_reuse(p.arch, work, case, paths[0], commands)
    log = (case / "run.log").read_text()
    require(re.findall(r"^batch (\w+)$", log, re.M) == list(PHASES) * 2 and "panic:" not in log
            and all(f"$ {cmd}\n" in log for cmd in commands.values())
            and log.endswith(f"submitted {new} result {n}\n$ "), case)
    a, b, c = json.loads((case / "io.json").read_text())
    require(writes(a, b) == (4, 4096, 0) and writes(b, c) == (5, 6144, 0), case)

    for op, blocks, prior, after in (("prepare", 1, before, prepared), ("submit", 2, prepared, committed)):
        staged = bytearray(prior)
        end = (3 + blocks) * 1024
        staged[3072:end] = after[3072:end]
        published = staged[:]
        published[2048:3072] = after[2048:3072]
        installed = bytearray(after)
        for raw in (published, installed):
            struct.pack_into("<I", raw, 2048, blocks)
        for phase, expected in zip(PHASES, (staged, published, installed), strict=True):
            img = case / f"{op}-{phase}.img"
            require(img.read_bytes() == expected, img)
            with p.boot(f"{file}-{img.stem}", img):
                require(p.vol == (staged if phase == "staged" else after), img)
                p.find(*other, 1, peer)
                request = file, slot, 177, pos, n
                if op == "prepare" and phase == "staged":
                    p.find(*specs[slot], 2, old)
                    p.ack(file, old, n, slot, duplicate=True)
                    require(p.reserve(*request) == new, img)
                if op == "prepare" or phase == "staged":
                    p.find(*request, 3, new)
                    p.submit(file, new, "Z" * n)
                require(p.vol == committed, (img, "different from uninterrupted commit"))
                p.late(file, slot, old)
                p.find(*request, 1, new)
                p.ack(file, new, n, slot)
                p.find(*other, 1, peer)
                p.ack(other[0], peer, other[-1], 1 - slot)


def audit(source, out, arch, mode, sha, replay):
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        work = None if replay else scratch
        kernel = None
        sector = mode == "narrow"
        flags = WIDE + (" -DPROJ7_SECTOR_ACK" if sector else "")
        if work:
            out.mkdir(parents=True)
            kernel, _ = build(arch, sha, out, work, sector)
            owner_probe(arch, work, flags, out)
        require((source / "load.sha256").read_bytes() == (out / "load.sha256").read_bytes() and
                (out / "revision").read_text().splitlines()[0] == f"{arch} {sha} {flags}", out)
        p = Proof(arch, out, kernel, sector)
        prior = source / "cuts"
        rid = records(superblock(prior / "before.img"))[0][2]
        spec = "left", 0, 81, 2, 4
        for name, state in (("before", 3), ("active", 1), ("commit", 1), ("ack", 2)):
            start = "commit.img" if name == "ack" else "before.img"
            cmd = f"receipt ack left {rid}" if name == "ack" else f"receipt submit left {rid} ABCD"
            image = stop(p, work, prior / start, name, cmd)
            expected = {3: "before", 1: "commit", 2: "acked"}[state]
            require(image.read_bytes() == (prior / (expected + ".img")).read_bytes(), name)
            with p.boot("recover-" + name, image):
                p.find(*spec, state, rid)
                if state == 3:
                    p.submit("left", rid, "ABCD")
                p.ack("left", rid, 4, 0, duplicate=state == 2)
                p.check("left", b"01ABCD6789XY\n")
            print(arch, mode, "owner", name, "PASS")

        # Seed only the allocation frontier. Make the last two allocations
        # through the normal application API and exercise full-width decimal IDs.
        start = json.loads((source / "reserve0.json").read_text())["start"]
        data = bytearray((source / "roots" / (start + ".img")).read_bytes())
        require(data[1088:1168] == bytes(80), source)
        struct.pack_into("<II", data, 1152, 0xfffffffd, 2)
        path = scratch / "near-end.img"
        path.write_bytes(data)
        with p.boot("limit", path):
            a = p.reserve(*spec)
            b = p.reserve("right", 1, 0xffffffff, 7, 3)
            require((a, b) == (0xfffffffe00000001, 0xffffffff00000001), (a, b))
            p.cmd(f"receipt cancel left {a}", f"cancelled {a}", (4, 4096))
        with p.boot("limit-write"):
            p.find("right", 1, 0xffffffff, 7, 3, 3, b)
            p.submit("right", b, "xyz")
        with p.boot("limit-ack"):
            p.find("right", 1, 0xffffffff, 7, 3, 1, b)
            p.ack("right", b, 3, 1)
        with p.boot("no-wrap"):
            p.find("right", 1, 0xffffffff, 7, 3, 2, b)
            p.cmd("receipt prepare fresh 21 0 1", "receipt: cannot reserve, check list")
            p.check("right", b"0123456xyzXY\n")
        require((p.boots, p.count) == (8, 18), (p.boots, p.count))
        print(arch, mode, "last two keys and no wrap PASS", p.boots, "boots", p.count, "commands")
        for slot in (0, 1):
            reuse(p, source, work, slot)
        require((p.boots, p.count) == (20, 124), (p.boots, p.count))
        print(arch, mode, "interrupted reuse PASS, total", p.boots, "boots", p.count, "commands")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checks", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    sha = (args.checks / "version").read_text().splitlines()[0]
    for arch in ("loongarch", "riscv"):
        for mode in ("wide", "narrow"):
            folder = f"{arch}-{mode}"
            audit(args.checks / "tickets" / (folder + "-current"), args.out / folder, arch, mode, sha, args.replay)
