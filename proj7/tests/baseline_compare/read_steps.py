"""Compare the root I/O gate and aligned-copy changes on one fixture per ISA."""
import argparse
import csv
from itertools import permutations
import json
from pathlib import Path
import re
import subprocess
import tempfile

from probe import patch, rebuild, trace
from run import BEFORE_ACK, BEFORE_GATE, READS, build, digest, require, sample

GATE = "bba654eee0ebce7a8672dae127947d022fa944b1"
FINAL = "2d80a0029452c201d508e190b7c1b370d12c7f31"


def extra_kernel(work, out, arch, name, revision):
    src = work / name
    src.mkdir()
    data = subprocess.check_output(["git", "archive", revision, "src"])
    subprocess.run(["tar", "xf", "-"], input=data, cwd=src, check=True)
    with (out / f"{name}.build.log").open("wb") as log:
        subprocess.run(["make", "-j4", f"ARCH={arch}", "kernel/kernel"], cwd=src / "src",
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    return src / "src/kernel/kernel"


def gate_counts(kernel):
    """Count the first timed 16 KiB pass, after 32 warm-up reads and EOF."""
    trace(kernel)
    src = kernel.parent
    file = src / "file.c"
    patch(file, "static int reads;", "static int reads, scans;\nvolatile int switches;")
    patch(file, "n == BSIZE && strncmp", "n == 512 && strncmp")
    patch(file, "++reads > 16 && reads <= 32", "++reads > 33 && reads <= 65")
    patch(file, "    wakeup(&root_io);", """    do {
      if(app == myproc()->pid)
        scans++;
      wakeup(&root_io);
    } while(0);""")
    patch(file, "if(reads == 32)", "if(reads == 65)")
    patch(file, r'wakes=%d\n", calls, blocks, wakes);',
          r'wakes=%d gate=%d sched=%d\n", calls, blocks, wakes, scans, switches);')
    patch(src / "proc.c", "  swtch(&p->context, &mycpu()->context);", """  extern volatile int app, switches;
  if(app == p->pid)
    switches++;
  swtch(&p->context, &mycpu()->context);""")


def count_runs(arch, out):
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        kernels, image, sha = build(arch, work, out, FINAL, BEFORE_GATE)
        versions = {"previous": BEFORE_ACK, "team": BEFORE_GATE, "candidate": FINAL}
        kernels["previous"] = extra_kernel(work, out, arch, "previous", BEFORE_ACK)
        for name, version in versions.items():
            kernel = kernels[name]
            gate_counts(kernel)
            rebuild(kernel, arch)
            log = out / f"{name}.log"
            sample(arch, name, kernel, image, sha, work, log, [("hot", 512, 1)])
            line, = re.findall(r"scan ipc=32 blocks=72 wakes=0 gate=(\d+) sched=(\d+)", log.read_text())
            require(int(line[0]) == (0 if name == "candidate" else 32), log)
            print(arch, version, digest(kernel), "gate", line[0], "sched", line[1], flush=True)


def run(arch, out):
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        kernels, image, sha = build(arch, work, out, FINAL, BEFORE_GATE)
        del kernels["buaa"]
        kernels["gate"] = extra_kernel(work, out, arch, "gate", GATE)
        cfg = json.loads((out / "build.json").read_text())
        cfg["gate"] = GATE
        cfg["hashes"]["gate"] = digest(kernels["gate"])
        (out / "build.json").write_text(json.dumps(cfg, indent=2)+"\n")
        writer = None
        for rnd, order in enumerate(permutations(kernels), 1):
            for slot, name in enumerate(order, 1):
                log = out / f"{rnd}-{name}.log"
                for row in sample(arch, name, kernels[name], image, sha, work, log, READS):
                    row.update(round=rnd, slot=slot, variant=name, image=sha, log=log.name)
                    if writer is None:
                        writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                f.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--counts", action="store_true")
    args = parser.parse_args()
    for arch in ("loongarch", "riscv"):
        out = args.out.resolve() / arch
        out.mkdir(parents=True)
        if args.counts:
            count_runs(arch, out)
        else:
            run(arch, out)
