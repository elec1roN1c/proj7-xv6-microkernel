"""Alternate paired kernels on the single-client, 256-call overwrite fixture."""
import argparse
import csv
from pathlib import Path
import re
import subprocess
import tempfile

from run import HERE, build, digest, require, sample
from run_pair import FLAGS, PREVIOUS_PAIR, SERIAL, audit
from write_phases import CLOCK, patch


def instrument(arch, kernel, out, name):
    # One guest writer, synchronous nested RPCs. Do not run this probe
    # under contention. Keep all reporting after the last sample.
    src = kernel.parents[1]
    header = CLOCK + """
struct cost {
  uint64 gate, total, rpc[2], block[2], device[2], writes[2];
};
extern struct cost cost;
extern int measuring, phase, writing;
extern uint64 kick_time;
"""
    (src / "kernel/cost.h").write_text(header)
    include = ('#include "defs.h"', '#include "defs.h"\n#include "cost.h"')
    patch(src / "kernel/file.c", [include,
        ("void\nfileinit", """struct cost cost;
int measuring = -1, phase, writing;
uint64 kick_time;

void
fileinit"""),
        ("    if(root || ext2 || fat32){\n#ifdef PROJ7_PAIR_WRITES", """
    int track = root && n == 4 && strncmp(myproc()->name, "pairbench", 16) == 0;
    uint64 start = stamp();
    if(root || ext2 || fat32){
#ifdef PROJ7_PAIR_WRITES"""),
        ("      ilock(f->ip);\n      int first", """      static int samples;
      if(track){
        if(samples >= 256) panic("extra sample");
        measuring = samples;
        cost.gate += stamp() - start;
      }
      ilock(f->ip);
      int first"""),
        ("        ret = fs_write_request(f, addr, n);", r'''        ret = fs_write_request(f, addr, n);
        if(track){
          cost.total += stamp() - start;
          measuring = -1;
          if(++samples == 256){
              struct cost *c = &cost;
              printf("cost %d %lu %lu %lu %lu %lu %lu %lu %lu %lu %lu\n", samples,
                     c->total, c->gate, c->rpc[0], c->block[0], c->device[0],
                     c->rpc[1], c->block[1], c->device[1], c->writes[0], c->writes[1]);
            }
        }''')])
    fs = "    int rc = kipc_guarded(pid, &msg, data, size, data ? IPC_TO_SERVER : 0, 0);"
    patch(src / "kernel/fswrite.c", [include, (fs, """    phase = op == SVC_FILE_ACK;
    uint64 started = stamp();
""" + fs + """
    if(measuring >= 0)
      cost.rpc[phase] += stamp() - started;""")])
    blk = "    int rc = kipc_guarded(pid, &msg, data, count * BSIZE, dir, 0);"
    if blk not in (src / "kernel/blkproxy.c").read_text():
        blk = blk.replace("count * BSIZE", "bytes")
    patch(src / "kernel/blkproxy.c", [include, (blk, """    writing = write;
    uint64 started = stamp();
""" + blk + """
    if(measuring >= 0 && write){
      cost.block[phase] += stamp() - started;
      cost.writes[phase]++;
    }""")])
    patch(src / "kernel/dev.c", [include,
        ("  notifydevice(s);", """  if(dev == DEV_BLOCK)
    kick_time = stamp();
  notifydevice(s);"""),
        ("  s->events &= ~(uint32)mask;", """  if(dev == DEV_BLOCK && writing && measuring >= 0 && (mask & DEV_EV_IRQ))
    cost.device[phase] += stamp() - kick_time;
  s->events &= ~(uint32)mask;""")])
    with (out / f"{name}.probe.log").open("wb") as log:
        subprocess.run(["make", "-j4", f"ARCH={arch}", FLAGS, "kernel/kernel"],
                       cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
    (out / f"{name}.sha256").write_text(digest(kernel) + "\n")


def parse(log):
    line, = re.findall(r"^cost ([0-9 ]+)$", log.read_text(), re.M)
    count, total, gate, w, wb, wd, a, ab, ad, nw, na = map(int, line.split())
    require((count, nw, na) == (256, 1280, 256), line)
    require(0 < wd <= wb <= w and 0 < ad <= ab <= a and total >= gate+w+a, line)
    return dict(total=total, gate=gate, fs_write=w-wb, block_write=wb-wd, device_write=wd,
                fs_ack=a-ab, block_ack=ab-ad, device_ack=ad, local=total-gate-w-a)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--phases", action="store_true")
    parser.add_argument("--previous", default=PREVIOUS_PAIR)
    args = parser.parse_args()
    arch, out = args.arch, args.out.resolve()

    def revision(ref):
        return subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                        ref + "^{commit}"], cwd=HERE, text=True).strip()

    out.mkdir(parents=True)
    names = ("previous", "candidate")
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, fixture = build(arch, work, out, revision(args.candidate), SERIAL,
                                        paired=True, previous_pair=revision(args.previous))
        if args.phases:
            for name in names:
                instrument(arch, kernels[name], out, name)
        writer = None
        for i in range(1, 7 if args.phases else 13):
            for name in names if i % 2 else names[::-1]:
                log = out / f"{i}-{name}.log"
                row, = sample(arch, name, kernels[name], image, fixture, work, log,
                              [("write", 4, 1)], retry_harts=True)
                require(audit(row, name, work / "trial.img", names, True) == 0, row)
                row.update(name=name, round=i, log=log.name)
                if args.phases:
                    row.update(parse(log))
                else:
                    row["ops"] = round(256e9/row["host_ns"], 3)
                if writer is None:
                    writer = csv.DictWriter(f, list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                f.flush()


if __name__ == "__main__":
    main()
