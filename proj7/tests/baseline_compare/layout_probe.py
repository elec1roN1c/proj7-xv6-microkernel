"""Factorial read comparison on temporary 43846a9 kernels."""
import argparse
import csv
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from run import BEFORE_LAYOUT, READS, build, digest, require, sample

VARIANTS = ("inline2", "split2", "inline1", "split1")
ORDER = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))


def variant(original, name):
    split = name.startswith("split")
    capacity = "IPC_DATA_MAX" if name.endswith("1") else "IPC_KERNEL_MAX"
    field = "  char *data;"
    if not split:
        field += f"\n  char staging[{capacity}];"
    code = original.replace("  char data[IPC_KERNEL_MAX];", field)
    if split:
        code = code.replace("static struct spinlock ipclock;",
                            f"static char staging[NPROC][{capacity}];\nstatic struct spinlock ipclock;")
    slot = "staging[p - proc]" if split else "own->staging"
    code = code.replace("  if(direction == IPC_TO_SERVER)\n    memmove(own->data, buf, size);",
                        f"""  own->data = {slot};
  if(size > IPC_DATA_MAX)
    own->data = buf;
  else if(direction == IPC_TO_SERVER)
    memmove(own->data, buf, size);""")
    return code.replace("  own->state = IDLE;\n  release(&ipclock);\n  return result;",
                        "  own->state = IDLE;\n  own->data = 0;\n  release(&ipclock);\n  return result;")


def compare(arch, out, scan):
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w", newline="") as f:
        work = Path(tmp)
        if scan:
            old, new = [subprocess.check_output(["git", "rev-parse", f"{v}^{{commit}}"],
                                                 text=True).strip() for v in scan]
            kernels, image, sha = build(arch, work, out, new, old)
            names, orders = ("team", "candidate"), ((0, 1), (1, 0)) * 4
        else:
            kernels, image, sha = build(arch, work, out, BEFORE_LAYOUT, BEFORE_LAYOUT)
            src = work / "candidate/src"
            path = src / "kernel/ipc.c"
            original = path.read_text()
            for name in VARIANTS:
                path.write_text(variant(original, name))
                with (out / f"{name}.build.log").open("wb") as log:
                    subprocess.run(["make", "-j4", f"ARCH={arch}", "kernel/kernel"], cwd=src,
                                   stdout=log, stderr=subprocess.STDOUT, check=True)
                kernels[name] = work / name
                shutil.copyfile(kernels["candidate"], kernels[name])
            names, orders = VARIANTS, ORDER
        hashes = {name: digest(kernels[name]) for name in names}
        require(len(set(hashes.values())) == len(names), hashes)
        (out / "variants.json").write_text(json.dumps(hashes, indent=2) + "\n")
        writer = None
        for rnd, order in enumerate(orders, 1):
            for slot, index in enumerate(order, 1):
                name = names[index]
                log = out / f"{rnd}-{name}.log"
                for row in sample(arch, name, kernels[name], image, sha, work, log, READS):
                    row.update(arch=arch, round=rnd, slot=slot, variant=name, image=sha, log=log.name)
                    if writer is None:
                        writer = csv.DictWriter(f, fieldnames=row, lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(row)
                f.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--scan", nargs=2, metavar=("OLD", "NEW"),
                        help="instead compare two production kernels in alternating order")
    args = parser.parse_args()
    for arch in ("loongarch", "riscv"):
        compare(arch, args.out.resolve() / arch, args.scan)
