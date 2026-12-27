"""Replace the console while a reader sleeps, then type during UART startup."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from run_inflight import replace_once

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from journal.run import Guest


def exercise(arch, src, log):
    with Guest(arch, src / "kernel/kernel", src / "fs.img", log, cpus=3) as guest:
        def send(data, marker):
            pos = len(guest.output)
            guest.proc.stdin.write(data)
            guest.proc.stdin.flush()
            guest.wait_for(marker, pos)

        guest.wait_for(b"~")
        send(b"...", b"\n$ ")
        send(b"consoletest inflight\n", b"reader waiting\n")
        send(b"@", b"~")
        send(b"OK\n", b"\n$ ")
        serial = bytes(guest.output).replace(b"\r", b"")
        ids = re.findall(rb"coninflight: old=(\d+) new=(\d+)", serial)
        if len(ids) != 1 or ids[0][0] == ids[0][1]:
            raise ValueError(f"expected a new console generation in {log}")
        for marker in (b"reader waiting\n", b"input verified\n", b"coninflight: counter=64\n",
                       b"coninflight: PASS\n"):
            if serial.count(marker) != 1:
                raise ValueError(f"expected one {marker!r} in {log}")
        if guest.shell("echo AFTER") != b"echo AFTER\nAFTER\n$ ":
            raise ValueError(f"unexpected shell output in {log}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=("riscv", "loongarch"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        shutil.copytree(HERE.parents[1] / "src", src)
        svc = src / "user/svcconsole.c"
        # The host releases the first boot with "..." and the replacement
        # with an actual three-byte line queued before its initial drain.
        replace_once(svc, "  init_uart();", """  init_uart();
  putc('~');
  while(rxw < 3)
    poll_rx();
  if(rxq[0] == '.')
    rxr = rxw;""")
        replace_once(svc, "  switch(c){", "  if(c == '@')\n    exit(1);\n  switch(c){")
        replace_once(src / "kernel/console.c", "      sleep(&cons.r, &cons.lock);",
                     r'''      if(strncmp(myproc()->name, "consoletest", 16) == 0)
        printf("reader waiting\n");
      sleep(&cons.r, &cons.lock);''')
        replace_once(src / "user/consoletest.c", r'  write(1, "KILLNOW\n", 8);',
                     r'''  char line[8];
  if(read(0, line, sizeof(line)) != 3 || memcmp(line, "OK\n", 3) != 0)
    exit(1);
  printf("input verified\n");''')
        with (out / "build.log").open("wb") as build:
            for targets in (["clean"], ["-j4", "kernel/kernel", "fs.img"]):
                subprocess.run(["make", f"ARCH={args.arch}", *targets], cwd=src,
                               stdout=build, stderr=subprocess.STDOUT, check=True)
        exercise(args.arch, src, out / "waiting.log")
        print(f"console waiting reader: PASS ({args.arch})")


if __name__ == "__main__":
    main()
