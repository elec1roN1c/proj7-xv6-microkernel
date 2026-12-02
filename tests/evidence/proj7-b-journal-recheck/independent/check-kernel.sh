#!/usr/bin/env bash
set -eu
set -o pipefail
arch="$1"
case "$arch" in
  riscv) tool=riscv64-unknown-elf ;;
  loongarch) tool=loongarch64-linux-gnu ;;
esac
mkdir /tmp/parent-tree /tmp/team-tree
cp -a /parent/src /tmp/parent-tree/
cp -a /input/. /tmp/team-tree/
for variant in parent team; do
  make -C "/tmp/$variant-tree/src" ARCH="$arch" -j4 kernel/kernel >/tmp/build.log 2>&1 || { tail -30 /tmp/build.log; exit 1; }
  "$tool-objcopy" -O binary "/tmp/$variant-tree/src/kernel/kernel" "/tmp/$variant.bin"
  echo "$arch $variant $(sha256sum "/tmp/$variant.bin")"
done
cd /tmp/team-tree/src
make ARCH="$arch" -j4 kernel/kernel-journal-test >/tmp/test-build.log 2>&1 || { tail -30 /tmp/test-build.log; exit 1; }
"$tool-nm" kernel/kernel > /tmp/normal.nm
"$tool-nm" kernel/kernel-journal-test > /tmp/test.nm
if grep -E ' (journal_test_run|journal_test_cut)$' /tmp/normal.nm; then exit 1; fi
test "$(grep -Ec ' T (journal_test_run|journal_test_cut)$' /tmp/test.nm)" -eq 2
grep -E ' T (journal_test_run|journal_test_cut)$' /tmp/test.nm
make ARCH="$arch" -j4 kernel/kernel >/tmp/rebuild.log 2>&1
"$tool-objcopy" -O binary kernel/kernel /tmp/rebuilt.bin
cmp /tmp/parent.bin /tmp/team.bin
cmp /tmp/parent.bin /tmp/rebuilt.bin
echo "$arch: ordinary loadable bytes match before and after test build; probe symbols only in test kernel: PASS"