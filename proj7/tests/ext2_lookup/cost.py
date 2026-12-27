"""Root-only cost controls. All experimental changes live in disposable source exports."""
import argparse
import csv
import json
from pathlib import Path
import statistics
import subprocess
import tempfile

from bench import build, digest, require, trial

# The fixture is immutable between warm-up and verification. This single-key
# memo deliberately has no invalidation and must never be used outside the test.
HIT = """  static uint64 remembered;
  int target = request->args[0] == ROOTINO;
  for(int j = 0; j < 7; j++)
    if(name[j] != "README"[j])
      target = 0;
  if(target && remembered){
    request->args[3] = remembered;
    return 0;
  }
"""


def instrument(src, label):
    if label in ("plain", "gate"):
        path = src / "kernel/sysfile.c"
        text = path.read_text()
        route = "omode == O_RDONLY ? namei_readonly(path) : namei(path)"
        require(text.count(route) == 1, route)
        text = text.replace(route, "namei(path)")
        if label == "plain":
            guard = "if(modifying || omode == O_RDONLY)"
            require(text.count(guard) == 2, guard)
            text = text.replace(guard, "if(modifying)")
        path.write_text(text)
    elif label == "memo":
        path = src / "user/svcfs.c"
        text = path.read_text()
        start = text.index("lookup_root(struct ipc_msg *request)")
        end = text.index("static int\nread_request", start)
        part = text[start:end]
        fetch = "  struct dinode *inode = root_inode(request->args[0]);"
        found = "      request->args[3] = de->inum;"
        require(part.count(fetch) == part.count(found) == 1, "unexpected lookup implementation")
        part = part.replace(fetch, HIT + fetch).replace(found, found + "\n      if(target)\n        remembered = de->inum;")
        path.write_text(text[:start] + part + text[end:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arch", choices=["riscv", "loongarch"])
    parser.add_argument("candidate")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True)
    sha = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options",
                                   args.candidate + "^{commit}"], text=True).strip()
    # "before" is the shared bench builder's disk-producing label, here unmodified.
    labels = ("plain", "gate", "memo", "full")
    times = {key: [] for key in labels}
    with tempfile.TemporaryDirectory() as tmp, (out / "samples.csv").open("w") as f:
        work = Path(tmp)
        kernels = {k: build(work, out, args.arch, "before" if k == "full" else k,
                            sha, instrument) for k in labels}
        image = work / "before/src/fs.img"
        hashes = {k: digest(v) for k, v in kernels.items()}
        require(len(set(hashes.values())) == 4, "duplicate experiment kernel")
        hashes["image"] = digest(image)
        hashes["program"] = digest(work / "before/src/user/_lookup")
        (out / "identity.json").write_text(json.dumps(dict(arch=args.arch, sha=sha, hashes=hashes, cpus=1), indent=2))
        writer = csv.writer(f)
        writer.writerow(("round", "variant", "backend", "calls", "host_ns", "reads_before",
                         "reads_after", "writes_before", "writes_after"))
        for i in range(8):
            order = labels[i % 4:] + labels[:i % 4]
            for key in (order if i < 4 else order[::-1]):
                row, = trial(work, out, args.arch, i, key, kernels[key], image, hashes["image"], ["xv6"])
                writer.writerow(row)
                times[key].append(row[4] / (1000 * row[3]))
                print(args.arch, *row, flush=True)
    for key in labels:
        print(args.arch, key, "median us", round(statistics.median(times[key]), 2))


if __name__ == "__main__":
    main()
