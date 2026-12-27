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
expect_gate=()
if [[ "${2:-}" == gate ]]; then
  # Keep the optional boot policy out of the developer's default build.
  scratch="$(mktemp -d)"
  trap 'rm -rf "$scratch"' EXIT
  cp -a "$src" "$scratch/src"
  src="$scratch/src"
  make -C "$src" ARCH="$arch" clean
  export CPPFLAGS="-DSVC_PROBE_BOOT_REQUIRED=1 ${CPPFLAGS:-}"
  expect_gate=(--expect-count "init: required svcprobe ready" 1)
elif [[ -n "${2:-}" ]]; then
  echo "Usage: bash tests/service/run.sh {riscv|loongarch} [gate]" >&2
  exit 2
fi

# User programs and the disk image share paths between the architectures.
if [[ ! -e "$src/.arch-$arch" || -e "$src/.arch-$other" ]]; then
  make -C "$src" ARCH="$arch" clean
fi
make -C "$src" ARCH="$arch" kernel/kernel fs.img
log="$here/logs/$arch${2:+-$2}.log"
ARCH="$arch" python3 "$here/../runner/run_qemu_case.py" \
  --case "service-$arch" --xv6-dir "$src" --commands "$here/cmds.sh" \
  --log "$log" --cpus "${TEST_CPUS:-3}" --prompt-wait --cmd-timeout 60 \
  "${expect_gate[@]}" \
  --expect-count "svctest: console before restart" 1 \
  --expect-count "svctest: filesystem read recovered" 1 \
  --expect-count "svctest: console after restart: 0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ" 1 \
  --expect-count "svctest: restart " 5 --expect-count "via=kill" 1 \
  --expect-count "svctest: supervisor restarted" 1 --expect-count "svctest: PASS" 1 \
  --expect-count "svcfiledemo: /README client=" 1 --expect-count "svcfiledemo: PASS" 1 \
  --reject "svctest: FAIL" --reject "svcfiledemo: FAIL" --reject "panic:" --reject "kerneltrap"
if [[ "${2:-}" == gate ]]; then
  awk '/init: required svcprobe ready/ { ready = NR }
       /init: starting sh/ && !shell { shell = NR }
       END { exit !(ready && shell && ready < shell) }' "$log"
fi
