#!/usr/bin/env bash
# Run the COMPLETE usertests suite (no -q; includes the six slow tests
# bigdir/manywrites/badwrite/execout/diskfull/outofinodes) on one
# architecture, mirroring the official CPUS=3 QEMU environment.
#
# Usage: bash tests/full_usertests.sh [riscv|loongarch]
#
# This is part of the pre-push gate together with tests/run_all.sh:
# a push must not happen unless both are green.
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
XV6_DIR="$ROOT_DIR/src"
ARCH="${1:-riscv}"
LOG_SUFFIX=""
if [ "$ARCH" != "riscv" ]; then
  LOG_SUFFIX="-$ARCH"
fi
LOG="$SCRIPT_DIR/test_baseline/logs/usertests-full$LOG_SUFFIX.log"

mkdir -p "$(dirname "$LOG")"

echo "[full_usertests] building $ARCH kernel and fs.img"
(
  cd "$XV6_DIR" || exit 1
  make ARCH="$ARCH" clean >/dev/null 2>&1
  rm -f fs.img ext2.img fat32.img
  make ARCH="$ARCH" kernel/kernel fs.img
) > /dev/null 2>&1 || {
  echo "[full_usertests] build failed"
  exit 1
}

echo "[full_usertests] running complete usertests on $ARCH (CPUS=3, no -q)"
# Each runner owns one make/QEMU process group. A suite finishing in
# another checkout must not interrupt an unrelated guest in this container.
if ARCH="$ARCH" python3 "$SCRIPT_DIR/runner/run_qemu_case.py" \
    --case full-usertests --xv6-dir "$XV6_DIR" --cpus 3 \
    --commands <(printf 'usertests\n') --log "$LOG" \
    --prompt-wait --cmd-timeout 1200 --boot-wait 0 \
    --expect-count 'usertests slow tests starting' 1 \
    --expect-count 'ALL TESTS PASSED' 1 \
    --reject 'SOME TESTS FAILED' --reject 'panic:' --reject 'kerneltrap' &&
    [ "$(grep -c '^test ' "$LOG")" -eq 69 ]; then
  echo "[full_usertests] $ARCH: PASS"
  echo "[full_usertests] log: $LOG"
  exit 0
fi

echo "[full_usertests] $ARCH: FAIL (see $LOG)"
exit 1
