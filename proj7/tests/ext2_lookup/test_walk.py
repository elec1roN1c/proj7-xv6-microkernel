"""Replay one serial path walk and ensure the link check cannot mask a fallback."""
from pathlib import Path
import sys

from run import audit_walk


def check(folder):
    raw = (folder / "kernel-lookup.log").read_text().splitlines()
    if raw.count("$ lookup walk") != 1:
        raise ValueError("expected one walk command")
    lines = raw[raw.index("$ lookup walk")+1:]
    audit_walk(lines)
    i = next(j for j, line in enumerate(lines) if line.startswith("walk slot "))
    slot, recheck = lines[i:i+2]
    _, _, app, service, _ = slot.split()
    variants = [
        [recheck], [slot], [recheck, slot], [slot, recheck, recheck],
        [f"walk slot {app} {app} 32", recheck], [f"walk slot {app} {service} 48", recheck],
        [slot, f"walk recheck {service}"], [slot, "lookup denied 53", recheck],
    ]
    cases = [lines[:i] + events + lines[i+2:] for events in variants]
    cases.append(lines[:i-1] + lines[i:])  # Drop an ordinary link component.
    for case in cases:
        try:
            audit_walk(case)
        except ValueError:
            continue
        raise ValueError("accepted an invalid path walk")
    print(f"walk: {len(cases)} invalid sequences rejected")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
