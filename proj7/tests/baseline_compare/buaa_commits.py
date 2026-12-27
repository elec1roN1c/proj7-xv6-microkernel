"""Count nonempty BUAA log commits in separate 256-write runs. No throughput claims."""
from pathlib import Path
import re
import sys
import tempfile

from probe import patch, rebuild
from run import BASE, BEFORE_GATE, build, digest, require, sample


def instrument(kernel):
    src = kernel.parent
    patch(src / "file.c", "      end_op();\n\n      if(r != n1)", """      extern void counted_end(int);
      counted_end(r == 4);

      if(r != n1)""")
    patch(src / "log.c", "void\nend_op(void)\n{", """static int pending, calls, commits, blocks;

void
counted_end(int recorded)
{""")
    patch(src / "log.c", "  log.outstanding -= 1;", """  pending += recorded;
  log.outstanding -= 1;""")
    patch(src / "log.c", "    commit();", """    if(pending){
      calls += pending;
      pending = 0;
      commits++;
      blocks += log.lh.n;
      if(calls == 256)
        printf("batch commits=%d blocks=%d\\n", commits, blocks);
    }
    commit();""")
    with (src / "log.c").open("a") as f:
        f.write("\nvoid end_op(void) { counted_end(0); }\n")


def run(arch, out):
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        kernels, image, sha = build(arch, work, out, team=BEFORE_GATE)
        kernel = kernels["buaa"]
        instrument(kernel)
        rebuild(kernel, arch)
        print(arch, BASE, digest(kernel), flush=True)
        for rnd in range(1, 4):
            for clients in (1, 2):
                log = out / f"{rnd}-{clients}.log"
                row, = sample(arch, "buaa", kernel, image, sha, work, log, [("write", 4, clients)])
                match, = re.findall(r"batch commits=(\d+) blocks=(\d+)", log.read_text())
                commits, blocks = map(int, match)
                # One write and one install per logged block, plus two header writes.
                ops = 2 * (blocks + commits)
                require(0 < commits <= 256 and blocks >= commits and
                        row["wr_operations"] == ops and row["wr_bytes"] == 1024 * ops, log)
                print(arch, log.name, "commits", commits, "blocks", blocks, "ops", ops, flush=True)


if __name__ == "__main__":
    for arch in ("loongarch", "riscv"):
        run(arch, Path(sys.argv[1]).resolve() / arch)
