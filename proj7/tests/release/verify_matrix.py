"""Check the release matrix, including every quick and slow upstream test name."""
from pathlib import Path
import re
import sys


def check(ok, error):
    if not ok:
        raise ValueError(error)


def verify(out):
    root = Path(__file__).resolve().parents[2]
    suites = (root / "tests/run_all.sh").read_text().split('SUITES="')[1].split('"')[0]
    jobs = suites.replace("\\", "").split()
    jobs += [f"{group}-{arch}" for group in ("full", "block_svc", "console_svc", "service")
             for arch in ("riscv", "loongarch")]
    check(len(set(jobs)) == 30 and (out / "list").read_text().split() == jobs, "suite list")
    check(sorted((out / "passes").read_text().splitlines()) ==
          sorted(f"{job} PASS" for job in jobs), "incomplete or duplicated suite")
    for job in jobs:
        log = (out / job / "run.log").read_text(errors="replace")
        check("result: pass" in log.lower() and "result: fail" not in log.lower(), job)
    source = (root / "src/user/usertests.c").read_text()
    names = []
    for section, count in (("quicktests", 63), ("slowtests", 6)):
        body = source.split(section + "[] = {")[1].split("};")[0]
        tests = re.findall(r'\{\s*\w+,\s*"(\w+)"', body)
        check(len(tests) == count, section)
        names.extend(tests)
    for arch in ("riscv", "loongarch"):
        folder = out / f"full-{arch}" / "tests/test_baseline/logs"
        path, = folder.glob("usertests-full*.log")
        raw = path.read_text()
        check(f"qemu-system-{arch}64 " in raw and "$ usertests\n" in raw and "-smp 3 " in raw, path)
        check(re.findall(r"^test (\w+):", raw, re.M) == names, path)
        check(raw.count("ALL TESTS PASSED") == raw.count("usertests slow tests starting") == 1
              and not any(s in raw for s in ("SOME TESTS FAILED", "panic:", "kerneltrap")), path)
        print(arch, "69/69 upstream names in order, including all 6 slow tests")
    print("PASS 30/30 suites")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
