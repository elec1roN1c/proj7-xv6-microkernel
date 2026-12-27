#!/usr/bin/env bash
set -eu

case "${1:-}" in
  riscv|loongarch) arch="$1" ;;
  *) echo "Usage: bash tests/ipc/run.sh {riscv|loongarch}" >&2; exit 2 ;;
esac

here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../src"
make -C "$src" ARCH="$arch" kernel/kernel fs.img

ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "ipc-$arch" --xv6-dir "$src" --commands "$here/cmds.sh" \
  --log "$here/logs/$arch.log" --cpus 3 --prompt-wait --cmd-timeout 60 \
  --expect-count "ipctest: user transfer 1024 bytes" 1 \
  --expect-count "ipctest: PASS" 1 --reject "ipctest: FAIL" --reject "panic:" \
  --reject "kerneltrap"
