"""Time the writer gate, WRITE commit and ACK commit on a temporary kernel."""
import argparse
import csv
import re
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


def inject(src):
    # The writer gate serializes all measured requests including the service's
    # two exclusive transactions. This fixture has no other file mutations.
    patch(src / "kernel/file.c", [
        ("void\nfileinit", CLOCK + """
uint64 write_ticks, ack_ticks;
static uint64 wait_ticks, held_ticks;
static int writes;

void
fileinit"""),
        ("      root_io_enter(1);\n      ilock(f->ip);",
         """      uint64 start = stamp();
      root_io_enter(1);
      uint64 entered = stamp();
      ilock(f->ip);"""),
        ("        ret = fs_write_request(f, addr, n);", r"""        ret = fs_write_request(f, addr, n);
        if(n == 4 && ret == 4){
          held_ticks += stamp() - entered;
          wait_ticks += entered - start;
          if(++writes == 256)
            printf("phases %lu %lu %lu %lu\n", wait_ticks, held_ticks, write_ticks, ack_ticks);
        }""")])
    patch(src / "kernel/fswrite.c", [
        ("static int\ncommit_write", CLOCK + """
extern uint64 write_ticks, ack_ticks;

static int
commit_write"""),
        ("  iunlock(ip);\n  end_op();\n  return result;", """  iunlock(ip);
  uint64 start = stamp();
  end_op();
  write_ticks += stamp() - start;
  return result;"""),
        ("      write_receipt(&receipt);\n      end_op();", """      write_receipt(&receipt);
      uint64 start = stamp();
      end_op();
      ack_ticks += stamp() - start;""")])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("commit")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.commit + "^{commit}"], cwd=HERE.parents[1], text=True).strip()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "phases.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, disk_sha = build(arch, work, out, sha, sha)
        src = work / "candidate/src"
        inject(src)
        with (out / "probe.build.log").open("wb") as log:
            subprocess.run(["make", "-j4", f"ARCH={arch}", "kernel/kernel"], cwd=src,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        kernel = kernels["candidate"]
        (out / "probe.sha256").write_text(digest(kernel) + "\n")
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow("arch round clients wait held write ack other wr_operations wr_bytes receipt".split())
        for rnd in range(1, 4):
            for clients in ((1, 2) if rnd % 2 else (2, 1)):
                log = out / f"{rnd}-{clients}.log"
                row, = sample(arch, "candidate", kernel, image, disk_sha, work, log,
                              [("write", 4, clients)])
                phases, = re.findall(rb"phases (\d+) (\d+) (\d+) (\d+)", log.read_bytes())
                wait, held, write, ack = map(int, phases)
                other = held - write - ack
                require(min(wait, write, ack, other) > 0, phases)
                writer.writerow([arch, rnd, clients, wait, held, write, ack, other,
                                 row["wr_operations"], row["wr_bytes"], row["receipt"]])
                f.flush()


if __name__ == "__main__":
    main()
