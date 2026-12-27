#!/usr/bin/env bash
# Run from the repository checkout with the development Docker image built.
set -euo pipefail

rev=$(git rev-parse --verify "${1:-HEAD}^{commit}")
image=${2:-proj7-xv6-dev:baseline}
image_id=$(docker image inspect --format '{{.Id}}' "$image")
out=$(mktemp -d /tmp/proj7-oracle-logs.XXXXXXXX)
work=$(mktemp -d /tmp/proj7-oracle-work.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
printf 'Commit %s\nDocker %s\nLogs %s\n' "$rev" "$image_id" "$out"

for mode in clean double-offset false-error; do
  tree="$work/$mode"
  mkdir "$tree"
  git archive "$rev" src tests/proxy tests/runner | tar -x -C "$tree"
  if [[ $mode != clean ]]; then
    python3 - "$tree/src/kernel/svcproxy.c" "$mode" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
if sys.argv[2] == "double-offset":
    old = "  s->result = result;\n  if(result > 0)\n    s->offset += result;"
    new = old.replace("+= result;", "+= 2 * result;")
else:
    old = "  return s->result;"
    new = "  return s->result > 0 ? -1 : s->result;"
if source.count(old) != 1:
    raise SystemExit(f"Expected one mutation site in {path.name}")
path.write_text(source.replace(old, new))
PY
  fi
  rc=0
  docker run --rm --network none --user "$(id -u):$(id -g)" \
    -v "$tree:/work" -w /work "$image_id" timeout -k 10 240 \
    bash tests/proxy/run.sh riscv >"$out/$mode-driver.log" 2>&1 || rc=$?
  serial="$out/$mode-guest.log"
  tr -d '\r' <"$tree/tests/proxy/logs/riscv.log" >"$serial"
  if [[ $mode == clean ]]; then
    [[ $rc == 0 && $(grep -acx 'proxytest: PASS' "$serial") == 1 ]]
  else
    reason="offset or size"
    if [[ $mode == false-error ]]; then reason="lost write result"; fi
    [[ $rc == 1 && $(grep -acE "^proxytest: FAIL $reason \(pid [0-9]+\)$" "$serial") == 1 ]]
    if grep -aqE '^proxytest: PASS$|panic:|kerneltrap' "$serial"; then exit 1; fi
  fi
  printf '%s: expected verdict confirmed (runner exit %d)\n' "$mode" "$rc"
  grep -aE '^proxytest: (FAIL|PASS)' "$serial"
done
