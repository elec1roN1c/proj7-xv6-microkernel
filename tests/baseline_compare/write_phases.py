"""Time the writer gate, WRITE commit and ACK commit on a temporary kernel."""
import argparse
from contextlib import contextmanager
import csv
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from run import HERE, build, digest, require, sample

CLOCK = """
static uint64
stamp(void)
{
#ifdef ARCH_LOONGARCH
  return __rdtime_d().dvalue;
#else
  return r_time();
#endif
}
"""


def patch(path, edits):
    text = path.read_text()
    for before, after in edits:
        require(text.count(before) == 1, before)
        text = text.replace(before, after)
    path.write_text(text)


def inject(src, detail):
    # The writer gate serializes all measured requests including the service's
    # two exclusive transactions. This fixture has no other file mutations.
    if detail:
        counters = "uint64 write_ticks, ack_ticks, ack_rpc, ack_resolve, ack_io, ack_writes;\nstruct proc *ack_owner;"
        externs = "extern uint64 write_ticks, ack_ticks, ack_rpc, ack_resolve;\nextern struct proc *ack_owner;"
        report = r"""printf("phases %lu %lu %lu %lu %lu %lu %lu %lu\n", wait_ticks, held_ticks,
                   write_ticks, ack_ticks, ack_rpc, ack_resolve, ack_io, ack_writes);"""
    else:
        counters = "uint64 write_ticks, ack_ticks;"
        externs = "extern " + counters
        report = r'printf("phases %lu %lu %lu %lu\n", wait_ticks, held_ticks, write_ticks, ack_ticks);'
    patch(src / "kernel/file.c", [
        ("void\nfileinit", CLOCK + """
%s
static uint64 wait_ticks, held_ticks;
static int writes;

void
fileinit""" % counters),
        ("      root_io_enter(1);\n\n    // Try one aligned",
         """      uint64 start = stamp();
      root_io_enter(1);
      uint64 entered = stamp();

    // Try one aligned"""),
        ("    }\n    root_io_leave(1);\n  } else {", r"""    }
    if(n == 4 && ret == 4){
      held_ticks += stamp() - entered;
      wait_ticks += entered - start;
      if(++writes == 256)
        %s
    }
    root_io_leave(1);
  } else {""" % report)])
    patch(src / "kernel/fswrite.c", [
        ("static int\ncommit_write", CLOCK + """
%s

static int
commit_write""" % externs),
        ("  iunlock(ip);\n  end_op();\n  return result;", """  iunlock(ip);
  uint64 start = stamp();
  end_op();
  write_ticks += stamp() - start;
  return result;""")])
    # ACK writes the receipt in place before end_op. Both modes must time
    # the same transaction, including the device write and the unlock.
    owner = "  ack_owner = myproc();\n" if detail else ""
    release = "\n  ack_owner = 0;" if detail else ""
    patch(src / "kernel/fswrite.c", [
        ("  begin_op_exclusive();\n  // Revalidate under the buffer lock.", owner + """  uint64 start = stamp();
  begin_op_exclusive();
  // Revalidate under the buffer lock."""),
        ("  brelse(bp);\n  end_op();", """  brelse(bp);
  end_op();
  ack_ticks += stamp() - start;""" + release)])
    if not detail:
        return
    patch(src / "kernel/fswrite.c", [
        ("  int result = size ? commit_write", """  uint64 resolving = stamp();
  int result = size ? commit_write"""),
        ("  acquire(&request_lock);\n  if(size){\n    request->written = result;", """  acquire(&request_lock);
  if(msg.op == SVC_FILE_ACK)
    ack_resolve += stamp() - resolving;
  if(size){
    request->written = result;"""),
        ("    int rc = kipc_guarded(pid, &msg, payload, size, size ? IPC_TO_SERVER : 0, 0);", """    uint64 start = stamp();
    int rc = kipc_guarded(pid, &msg, payload, size, size ? IPC_TO_SERVER : 0, 0);
    if(op == SVC_FILE_ACK)
      ack_rpc += stamp() - start;""")])
    patch(src / "kernel/bio.c", [
        ("void\nbwrite", CLOCK + """
extern struct proc *ack_owner;
extern uint64 ack_io, ack_writes;

void
bwrite"""),
        ("  hal_disk_rw(b, 1);", """  uint64 start = stamp();
  hal_disk_rw(b, 1);
  if(ack_owner == myproc()){
    ack_io += stamp() - start;
    ack_writes++;
  }""")])


@contextmanager
def workspace(reference):
    if reference is None:
        with tempfile.TemporaryDirectory() as tmp:
            yield Path(tmp)
        return
    # GCC embeds the absolute build directory in the guest's DWARF.
    # Recreate only an unused mkdtemp name directly under this runner's TMPDIR.
    parent = Path(tempfile.gettempdir()).resolve()
    boot = (reference / "seed.log").read_text().splitlines()[0]
    match = re.search(r" -kernel (.+?)/buaa/src/kernel/kernel ", boot)
    require(match, "missing reference build path")
    work = Path(match[1])
    require(work.parent == parent and re.fullmatch(r"tmp[a-z0-9_]{8}", work.name),
            "run under the original temporary directory parent")
    work.mkdir(mode=0o700)
    try:
        yield work
    finally:
        shutil.rmtree(work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("commit")
    parser.add_argument("out", type=Path)
    parser.add_argument("--reference", type=Path, help="match the program and seed disk from a root run")
    parser.add_argument("--ack-detail", action="store_true",
                        help="also time the ACK IPC round trip, service handling and block writes")
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.commit + "^{commit}"], cwd=HERE.parents[1], text=True).strip()
    out.mkdir(parents=True)
    with workspace(args.reference) as work, (out / "phases.csv").open("w", newline="") as f:
        seed = args.reference / "seed.img.xz" if args.reference else None
        kernels, image, disk_sha = build(arch, work, out, sha, sha, seed=seed)
        if args.reference:
            ref = json.loads((args.reference / "build.json").read_text())
            actual = json.loads((out / "build.json").read_text())
            for key in ("candidate", "arch", "base", "cpus"):
                require(actual[key] == ref[key], key)
            for key in ("binary", "image", "candidate", "buaa"):
                require(actual["hashes"][key] == ref["hashes"][key], key)
        src = work / "candidate/src"
        inject(src, args.ack_detail)
        with (out / "probe.build.log").open("wb") as log:
            subprocess.run(["make", "-j4", f"ARCH={arch}", "kernel/kernel"], cwd=src,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        kernel = kernels["candidate"]
        (out / "probe.sha256").write_text(digest(kernel) + "\n")
        writer = csv.writer(f, lineterminator="\n")
        extra = ["rpc", "resolve", "io", "ack_writes"] if args.ack_detail else []
        writer.writerow("arch round clients wait held write ack".split() + extra +
                        "other wr_operations wr_bytes receipt".split())
        for rnd in range(1, 4):
            for clients in ((1, 2) if rnd % 2 else (2, 1)):
                log = out / f"{rnd}-{clients}.log"
                row, = sample(arch, "candidate", kernel, image, disk_sha, work, log,
                              [("write", 4, clients)])
                phases, = re.findall(rb"^phases ([0-9 ]+)$", log.read_bytes(), re.M)
                wait, held, write, ack, *details = map(int, phases.split())
                other = held - write - ack
                require(min(wait, write, ack, other) > 0 and len(details) == len(extra), phases)
                if details:
                    rpc, resolve, io, writes = details
                    require(held - write > rpc > resolve > ack > io > 0 and writes == 256, phases)
                writer.writerow([arch, rnd, clients, wait, held, write, ack, *details, other,
                                 row["wr_operations"], row["wr_bytes"], row["receipt"]])
                f.flush()


if __name__ == "__main__":
    main()
