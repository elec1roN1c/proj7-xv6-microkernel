#!/usr/bin/env bash
set -eu

arch="${1:-${TEST_ARCH:-riscv}}"
case "$arch" in
  riscv) ;;
  loongarch) ;;
  *) echo "Usage: bash tests/block_svc/run.sh {riscv|loongarch}" >&2; exit 2 ;;
esac
here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../src"
other=$([[ "$arch" == riscv ]] && echo loongarch || echo riscv)

if [[ ! -e "$src/.arch-$arch" || -e "$src/.arch-$other" ]]; then
  make -C "$src" ARCH="$arch" clean
fi
make -C "$src" ARCH="$arch" kernel/kernel fs.img

log="$here/logs/$arch.log"
ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "block-svc-$arch" --xv6-dir "$src" --commands "$here/cmds.sh" \
  --log "$log" --cpus "${TEST_CPUS:-3}" --prompt-wait --cmd-timeout 120 \
  --expect-count "svcblock: mapped" 2 \
  --expect-count "svcblock: ready" 2 \
  --expect-count "blkprobe: PASS" 1 \
  --expect-count "blkfault: old=" 1 \
  --expect-count "blkfault: new=" 1 \
  --expect-count "blkfault: PASS" 1 \
  --reject "blkprobe: FAIL" --reject "blkfault: FAIL" \
  --reject "panic:" --reject "kerneltrap"
