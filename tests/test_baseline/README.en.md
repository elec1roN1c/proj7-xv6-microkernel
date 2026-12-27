# test_baseline

[中文](README.md) | [English](README.en.md)

## Purpose

Run the stock xv6-riscv rev5 regression tests on the modified system to confirm that the original process, memory, file-system, and syscall behavior has not regressed. Maps to proj7 task 2 (pass the bundled tests).

## Coverage

- All quick tests of `usertests -q` (60+ items covering processes, memory, file system, and syscalls).
- Both architectures: RISC-V and LoongArch64, CPUS=3, using the unmodified guest program with the updated host driver `test-xv6.py`.
- The complete run (without `-q`, adding the six slow tests bigdir, manywrites, badwrite, execout, diskfull, outofinodes) is handled by `tests/full_usertests.sh`.

## Key assertions

- expect: output ends with `ALL TESTS PASSED`.
- reject: `panic:`.
- `run.sh` wraps the run in a 420 s timeout: the host driver streams serial bytes in order and enforces a 300 s monotonic deadline for the quick suite. Silence, EOF, panic and partial verdicts fail. Run `python3 tests/runner/test_serial.py` for host checks.

## Links

- Proj7 task 2.
- Full-run evidence: `tests/evidence/usertests-full-*.txt`.
