"""Cancel the middle of three queued writers sharing one xv6 file offset."""
import argparse
import io
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest

# Hold the first ticket until both successors have entered the real wait loop.
BARRIER = r"""
    if(strncmp(myproc()->name, "queue", 16) == 0 && count < 3){
      int slot = count++;
      ids[slot] = myproc()->pid;
      if(slot == 2)
        wakeup(ids);
      if(slot == 0){
        while(count < 3 || !reader_ready)
          sleep(ids, &root_io.lock);
        printf("queue order %d %d %d\n", ids[0], ids[1], ids[2]);
        if(kkill(ids[1]) < 0)
          panic("queue cancel");
      }
    }"""

# The fourth child invokes exec before the first ticket can be released.
# The barrier uses its own channel so the normal gate must wake the reader.
READER = r"""
  if(!write && !reader_ready && strncmp(myproc()->name, "queue", 16) == 0){
    while(count < 3)
      sleep(ids, &root_io.lock);
    printf("queue exec %d waiting %d\n", myproc()->pid,
           (int)(root_io.next_writer - root_io.serving));
    reader_ready = 1;
    wakeup(ids);
  }"""


def boot(arch, kernel, disk, log, phase):
    with Guest(arch, kernel, disk, log, cpus=3) as g:
        g.wait_for(b"\n$ ")
        reply = g.shell(f"queue {phase}").decode()
    if f"queue PASS {phase}\n" not in reply:
        raise ValueError(reply)
    return reply


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    parser.add_argument("--with-exec", action="store_true")
    args = parser.parse_args()
    phase = "mixed" if args.with_exec else "run"
    args.out.mkdir(parents=True)
    git = ["git", "-C", str(HERE.parents[1])]
    sha = subprocess.check_output([*git, "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    print(args.arch, sha, flush=True)
    with tempfile.TemporaryDirectory(prefix="queue-") as tmp:
        work = Path(tmp)
        archive = subprocess.check_output([*git, "archive", sha, "src"])
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(work, filter="data")
        src = work / "src"
        shutil.copyfile(HERE / "queue.c", src / "user/queue.c")
        overlay = work / "queue.mk"
        overlay.write_text("UPROGS += user/_queue\nfs.img: user/_queue\n"
                           "user/_queue: private LDFLAGS += --strip-debug\n")
        make = ["make", "-j4", "-f", "Makefile", "-f", str(overlay), f"ARCH={args.arch}"]
        normal = work / "normal"
        kernel = src / "kernel/kernel"
        with (args.out / "build.log").open("wb") as log:
            subprocess.run(make + ["kernel/kernel", "fs.img"], cwd=src, check=True,
                           stdout=log, stderr=log)
            shutil.copyfile(kernel, normal)
            source = src / "kernel/file.c"
            marker = "    uint64 ticket = root_io.next_writer++;"
            code = source.read_text()
            if code.count(marker) != 1:
                raise ValueError("expected a ticket gate")
            gate = "  acquire(&root_io.lock);\n  if(write){"
            if code.count(gate) != 1:
                raise ValueError("expected one gate entry")
            initial = 0 if args.with_exec else 1
            state = f"  static int ids[3], count, reader_ready = {initial};\n"
            probe = READER if args.with_exec else ""
            code = code.replace(gate, state + "  acquire(&root_io.lock);" + probe + "\n  if(write){")
            source.write_text(code.replace(marker, marker + BARRIER))
            subprocess.run(make + ["kernel/kernel"], cwd=src, check=True, stdout=log, stderr=log)
        seed = src / "fs.img"
        boot(args.arch, normal, seed, args.out / "seed.log", "seed")
        for rnd in range(1, 6):
            disk = work / "trial.img"
            shutil.copyfile(seed, disk)
            reply = boot(args.arch, kernel, disk, args.out / f"run-{rnd}.log", phase)
            if args.with_exec:
                waiting = re.findall(r"queue exec (\d+) waiting 3\n", reply)
                done = re.findall(r"queue exec (\d+) done\n", reply)
                if len(waiting) != 1 or waiting != done:
                    raise ValueError(reply)
            first, middle, last = re.search(r"queue order (\d+) (\d+) (\d+)", reply).groups()
            results = re.findall(r"queue child (\d+) status (-?\d+)", reply)
            if len(results) != 3 or dict(results) != {first: "0", middle: "-1", last: "0"}:
                raise ValueError(reply)
            boot(args.arch, normal, disk, args.out / f"cold-{rnd}.log", "cold")
            print(f"round {rnd} PASS {first} -> cancel {middle} -> {last}, NEXTNEXTijkl",
                  flush=True)


if __name__ == "__main__":
    main()
