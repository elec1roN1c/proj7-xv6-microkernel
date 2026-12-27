#!/usr/bin/env bash
set -eu

case "${1:-}" in
  riscv) other=loongarch ;;
  loongarch) other=riscv ;;
  *) echo "Usage: bash tests/proxy/run.sh {riscv|loongarch} [rounds] [serial-log]" >&2; exit 2 ;;
esac
arch="$1"
rounds="${2-1}"
if [[ $# -gt 3 || ! $rounds =~ ^[1-9][0-9]*$ ]]; then
  echo "Expected a positive round count and an optional serial-log path." >&2
  exit 2
fi
here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../src"
log="${3:-$here/logs/$arch.log}"
[[ $log == /* ]] || log="$PWD/$log"

if [[ ! -e "$src/.arch-$arch" || -e "$src/.arch-$other" ]]; then
  make -C "$src" ARCH="$arch" clean
fi
make -C "$src" ARCH="$arch" kernel/kernel fs.img
commands="$(mktemp)"
trap 'rm -f -- "$commands"' EXIT
for ((i=0; i<rounds; i++)); do cat "$here/cmds.sh"; done > "$commands"
ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "proxy-$arch" --xv6-dir "$src" --commands "$commands" \
  --log "$log" --cpus 3 --prompt-wait --cmd-timeout 60 \
  --expect-count "proxytest: committed headtail!" "$rounds" \
  --expect-count "proxytest: not-committed tail!" "$rounds" \
  --expect-count "proxytest: lost ACK headtail!" "$rounds" \
  --expect-count "proxytest: surviving fd headtail!" "$rounds" \
  --expect-count "proxytest: uncertain receipt resolved once" "$rounds" \
  --expect-count "proxytest: live backend cancelled" "$rounds" \
  --expect-count "proxytest: PASS" "$rounds" \
  --reject "proxytest: FAIL" --reject "exec proxytest failed" --reject "panic:" --reject "kerneltrap"
