#!/usr/bin/env bash
set -eu

case "${1:-}" in
  riscv) other=loongarch ;;
  loongarch) other=riscv ;;
  *) echo "Usage: bash tests/proxy/run.sh {riscv|loongarch}" >&2; exit 2 ;;
esac
arch="$1"
here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../src"

if [[ ! -e "$src/.arch-$arch" || -e "$src/.arch-$other" ]]; then
  make -C "$src" ARCH="$arch" clean
fi
make -C "$src" ARCH="$arch" kernel/kernel fs.img
ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "proxy-$arch" --xv6-dir "$src" --commands "$here/cmds.sh" \
  --log "$here/logs/$arch.log" --cpus 3 --prompt-wait --cmd-timeout 60 \
  --expect-count "proxytest: committed headtail!" 1 \
  --expect-count "proxytest: not-committed tail!" 1 \
  --expect-count "proxytest: lost ACK headtail!" 1 \
  --expect-count "proxytest: surviving fd headtail!" 1 \
  --expect-count "proxytest: live backend cancelled" 1 --expect-count "proxytest: PASS" 1 \
  --reject "proxytest: FAIL" --reject "panic:" --reject "kerneltrap"
