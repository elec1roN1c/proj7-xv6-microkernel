#!/usr/bin/env bash
set -euo pipefail

arch="${1:-}"
rounds="${2-1}"
if [[ $# -gt 3 || ! $arch =~ ^(riscv|loongarch)$ || ! $rounds =~ ^[1-9][0-9]*$ ]]; then
  echo "Usage: bash tests/verify_a.sh {riscv|loongarch} [positive-proxy-rounds] [artifact-root]" >&2
  exit 2
fi

tests="$(cd "$(dirname "$0")" && pwd)"
out="${3:-$tests/logs/verify-a}"
mkdir -p "$out"
run="$(mktemp -d "$(cd "$out" && pwd)/$arch.XXXXXXXX")"
printf 'A acceptance: %s, %s proxy rounds\nLogs: %s\n' "$arch" "$rounds" "$run"

# The service runner cleans shared build products on architecture switches.
for suite in service ipc proxy; do
  args=("$arch")
  if [[ $suite == proxy ]]; then
    args+=("$rounds" "$run/proxy.log")
  fi
  started="$run/.started"
  touch "$started"
  status=0
  bash "$tests/$suite/run.sh" "${args[@]}" 2>&1 | tee "$run/$suite-run.log" || status=$?
  if [[ $suite != proxy ]]; then
    raw="$tests/$suite/logs/$arch.log"
    # A build failure can leave a previous run's serial log in place.
    if (( status == 0 )) || [[ $raw -nt $started ]]; then
      cp "$raw" "$run/$suite.log"
    fi
  fi
  rm -f "$started"
  if (( status != 0 )); then
    printf 'A acceptance: FAIL (%s, exit %d)\nLogs: %s\n' "$suite" "$status" "$run" >&2
    exit "$status"
  fi
done
printf 'A acceptance: PASS (%s, %s proxy rounds)\nLogs: %s\n' "$arch" "$rounds" "$run"
