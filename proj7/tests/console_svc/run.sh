#!/usr/bin/env bash
set -eu

arch="${1:-${TEST_ARCH:-riscv}}"
case "$arch" in
  riscv) ;;
  loongarch) ;;
  *) echo "Usage: bash tests/console_svc/run.sh {riscv|loongarch}" >&2; exit 2 ;;
esac
here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../../src"
other=$([[ "$arch" == riscv ]] && echo loongarch || echo riscv)

if [[ ! -e "$src/.arch-$arch" || -e "$src/.arch-$other" ]]; then
  make -C "$src" ARCH="$arch" clean
fi
make -C "$src" ARCH="$arch" kernel/kernel fs.img

# Input, editing echo and output all go through the user-mode console
# service.  Send raw backspace (0x7f) and ^U (0x15) to exercise the
# service-side line editor.
cmd=$(mktemp)
trap 'rm -f "$cmd"' EXIT
{
  printf 'echo CONSOLE_INPUT_BEFORE\n'
  printf 'echo ZZZ\x7f\x7f\x7fEDIT_OK\n'
  printf 'echo KILL\x15echo KILL_OK\n'
  printf 'consoletest\n'
  printf 'echo CONSOLE_INPUT_AFTER\n'
} > "$cmd"

log="$here/logs/$arch.log"
mkdir -p "$here/logs"
ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "console-svc-$arch" --xv6-dir "$src" --commands "$cmd" \
  --log "$log" --cpus "${TEST_CPUS:-3}" --prompt-wait --cmd-timeout 180 \
  --expect-count "svcconsole: mapped" 2 \
  --expect-count "svcconsole: ready" 2 \
  --expect-count "CONSOLE_INPUT_BEFORE" 2 \
  --expect-count "EDIT_OK" 2 \
  --expect-count "KILL_OK" 2 \
  --expect-count "consoletest: console before restart pid=" 1 \
  --expect-count "consoletest: killed pid=" 1 \
  --expect-count "consoletest: console after restart pid=" 1 \
  --expect-count "consoletest: PASS" 1 \
  --expect-count "CONSOLE_INPUT_AFTER" 2 \
  --reject "ZZZEDIT_OK" --reject "KILLecho" \
  --reject "consoletest: dev_map allowed" \
  --reject "consoletest: readlog allowed" \
  --reject "consoletest: input allowed" \
  --reject "consoletest: ctrl allowed" \
  --reject "consoletest: FAIL" --reject "panic:" --reject "kerneltrap"
