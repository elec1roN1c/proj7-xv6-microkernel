"""Count work on the first hot scan. Never use these instrumented kernels for timing."""
import argparse
from pathlib import Path
import subprocess
import tempfile

from run import build, require, sample


def patch(path, old, new):
    text = path.read_text()
    require(text.count(old) == 1, (path, old))
    path.write_text(text.replace(old, new))


def trace(kernel):
    src = kernel.parent.parent
    file = src / "kernel/file.c"
    lock = src / "kernel/sleeplock.c"
    patch(file, "struct devsw devsw[NDEV];", """struct devsw devsw[NDEV];
volatile int app, server, calls, blocks, wakes;
static int reads;""")
    patch(file, "    if(service_dev && f->ip->type == T_FILE)", """
    if(n == BSIZE && strncmp(myproc()->name, "pairbench", 16) == 0 &&
       ++reads > 16 && reads <= 32)
      app = myproc()->pid;
    if(service_dev && f->ip->type == T_FILE)""")
    patch(file, "    struct ipc_msg request = msg;", """    struct ipc_msg request = msg;
    if(app && msg.op == SVC_FS_READ_INODE){
      server = pid;
      calls++;
    }""")
    patch(file, "      root_io_leave(0);", """      root_io_leave(0);
    if(app){
      app = server = 0;
      if(reads == 32)
        printf("scan ipc=%d blocks=%d wakes=%d\\n", calls, blocks, wakes);
    }""")
    patch(src / "kernel/block.c", "  return result;\n}", """  extern volatile int server, blocks;
  if(result == 0 && myproc()->pid == server)
    blocks++;
  return result;
}""")
    patch(lock, "wakeup(lk);", """do {
      extern volatile int app, server, wakes;
      if(myproc()->pid == app || myproc()->pid == server)
        wakes++;
      wakeup(lk);
    } while(0);""")


def contention(kernel):
    file = kernel.parent / "file.c"
    lock = kernel.parent / "sleeplock.c"
    # Independent two-client run. No scan counters while both readers run.
    patch(file, "n == BSIZE && strncmp", "0 && n == BSIZE && strncmp")
    patch(lock, "lk->waiters--;", """lk->waiters--;
    static int seen;
    if(strncmp(myproc()->name, "pairbench", 16) == 0 &&
       __sync_bool_compare_and_swap(&seen, 0, 1))
      printf("pairbench resumed\\n");""")


def rebuild(kernel, arch):
    src = kernel.parent.parent
    subprocess.run(["make", "-j4", f"ARCH={arch}", "kernel/kernel"], cwd=src,
                   stdout=subprocess.DEVNULL, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        kernels, image, sha = build(args.arch, work, out, args.candidate)
        for name, expected in (("team", 52), ("candidate", 0)):
            kernel = kernels[name]
            trace(kernel)
            rebuild(kernel, args.arch)
            log = out / f"scan-{name}.log"
            sample(args.arch, name, kernel, image, sha, work, log, [("hot", 1024, 1)])
            require(f"scan ipc=16 blocks=36 wakes={expected}\n" in log.read_text(), log)
        kernel = kernels["candidate"]
        contention(kernel)
        rebuild(kernel, args.arch)
        log = out / "contended.log"
        sample(args.arch, "candidate", kernel, image, sha, work, log, [("hot", 1024, 2)])
        require("pairbench resumed\n" in log.read_text(), log)


if __name__ == "__main__":
    main()
