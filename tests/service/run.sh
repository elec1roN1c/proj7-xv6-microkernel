#!/usr/bin/env bash
set -eu

case "${1:-}" in
  riscv) other=loongarch ;;
  loongarch) other=riscv ;;
  *) echo "Usage: bash tests/service/run.sh {riscv|loongarch}" >&2; exit 2 ;;
esac
arch="$1"
here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../src"

# User programs and the disk image share paths between the architectures.
if [[ ! -e "$src/.arch-$arch" || -e "$src/.arch-$other" ]]; then
  make -C "$src" ARCH="$arch" clean
fi
make -C "$src" ARCH="$arch" kernel/kernel fs.img
ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "service-$arch" --xv6-dir "$src" --commands "$here/cmds.sh" \
  --log "$here/logs/$arch.log" --cpus 3 --prompt-wait --cmd-timeout 60 \
  --expect-count "svctest: restart " 5 --expect-count "via=kill" 1 \
  --expect-count "svctest: PASS" 1 \
  --reject "svctest: FAIL" --reject "panic:" --reject "kerneltrap"
