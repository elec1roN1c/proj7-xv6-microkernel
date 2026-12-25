"""Tie a three-version comparison to the guest logs, runner output and revision IDs."""
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys

from run import BASE, require


def console(path, arch, variant):
    text = path.read_text()
    line = text.splitlines()[0]
    require(line.startswith(f"qemu-system-{arch}64 ") and "-smp 3 " in line and
            f"/{variant}/src/kernel/kernel" in line and "cache=directsync" in line and
            not re.search("FAIL|panic:|kerneltrap", text), path)
    require(("init: required svcfs ready" in text) == (variant != "buaa"), path)
    return text


def verify(out):
    env = (out / "environment").read_text().splitlines()
    candidate, mask = env[1], json.loads(env[4])
    log = (out / "run.log").read_text()
    require(log.endswith("EXIT:0\n"), "run did not finish")
    expected = []
    team = None
    for arch in ("riscv", "loongarch"):
        root = out / "root" / arch
        for family in ("root", "growth"):
            c = json.loads((out / family / arch / "build.json").read_text())
            if team is None:
                team = c["current"]
            require((c["arch"], c["base"], c["current"], c["candidate"], c["cpus"]) ==
                    (arch, BASE, team, candidate, mask), (family, arch))
        paths = json.loads((out / "depth" / arch / "identity.json").read_text())
        require(paths["versions"] == {"before": BASE, "inline": team, "cache": candidate} and
                paths["arch"] == arch and paths["cpus"] == 3, arch)
        with (root / "samples.csv").open() as f:
            rows = list(csv.DictReader(f))
        require(len(rows) == 126, root)
        for r in rows:
            name, mode = r["variant"], r["mode"]
            trial = root / r["log"]
            require(re.fullmatch(rf"{r['round']}-[0-3]-{name}\.log", r["log"]), r)
            case = f"{r['chunk']} {r['clients']}"
            command = f"$ pairbench {mode} {case}\nREADY\n\n!\n verified\n"
            require(console(trial, arch, name).count(command) == 1, trial)
            expected.append(f"{trial.name} {mode} {case} {int(r['host_ns'])//1000} "
                            f"{r['rd_operations']} {r['wr_operations']}")
            if mode == "write":
                cold = console(trial.with_suffix(".reboot.log"), arch, name)
                require(cold.count(f"$ pairbench check {case}\nchecked\n") == 1, trial)
    require(expected == re.findall(r"^\d+-\d+-\w+\.log (?:hot|cold|write) .+$", log, re.M),
            "root command order, time or device counters differ from stdout")
    timeouts = list(out.rglob("*.boot-timeout-*.log"))
    for path in timeouts:
        text = path.read_text()
        require("qemu-system-loongarch64 " in text and "hart " in text and
                "init:" not in text and "$ " not in text, path)
    require(Counter(p.name for p in timeouts) ==
            Counter(re.findall(r"^pre-shell timeout: (.+)$", log, re.M)), "lost timeout log")
    print(candidate, "252 root samples, 108 reboot checks, three version sets match,",
          len(timeouts), "pre-shell timeouts recorded")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
