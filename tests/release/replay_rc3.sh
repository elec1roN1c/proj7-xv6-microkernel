#!/usr/bin/env bash
# Replay the RC3 records separately from the archived RC2 controls.
set -euo pipefail
out=$(realpath -m "${1:?provide a new output directory}")
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1
r=tests/evidence/proj7-rc3
tree=$(tail -1 "$r/version")
sha256sum --quiet -c "$r/manifest.sha256"
mkdir -p "$out/matrix"
cp "$r/matrix/"{list,passes,version} "$out/matrix"
tar xzf "$r/matrix/records.tgz" -C "$out/matrix"
python3 tests/release/verify_matrix.py "$out/matrix" | tee "$out/matrix.txt"
cmp "$out/matrix.txt" "$r/matrix/check.txt"
tar xzf "$r/model/model.tgz" -C "$out"
python3 tests/fs_model/audit.py --full "$out/model/riscv" "$out/model/loongarch"
python3 tests/release/rev5/run.py --rc3
python3 -m tarfile --filter data -e "$r/rev5-event.tar.xz" "$out/rev5-event"
python3 tests/release/rev5/run.py --check "$out/rev5-event"
python3 tests/release/rev5/test_cut.py "$out/rev5-event"
python3 tests/inline_redo/test_serial.py
for part in matrix model lookup fs-cases integration-riscv integration-loongarch; do
  test "$(tail -1 "$r/$part/version")" = "$tree"
done
d=tests/inline_redo
python3 -m tarfile --filter data -e "$d/dual.tar.xz" "$out/inline"
sha256sum --quiet -c "$out/inline/inputs.sha256"
test "$(cat "$out/inline/source-tree")" = "$tree"
for arch in riscv loongarch; do
  python3 "$d/run.py" "$arch" "$out/inline/$arch"
done | cmp - "$d/summary.txt"
for arch in riscv loongarch; do
  test "$(cat "$out/model/$arch/revision")" = "$(head -1 "$r/model/version")"
  grep -Fx "$arch role checks PASS" "$r/roles.txt"
  for stage in live cold; do
    grep -Fx "limits $stage PASS" "$r/limits/$arch-$stage.txt"
  done
  tar xzf "$r/lookup/$arch.tar.gz" -C "$out"
  python3 tests/ext2_lookup/audit.py "$out/lookup-$arch" | tee "$out/lookup-$arch.txt"
  grep -Fxq "confirm PASS: 21 malformed replies refused and 3 service replacements" "$out/lookup-$arch.txt"
  i="$r/integration-$arch"
  grep -F "$arch integration checks PASS" "$i/run.txt"
  python3 -m tarfile --filter data -e "$i/records.tar.xz" "$out/$arch"
  test "$(cat "$out/$arch/revision.txt")" = "$arch $(head -1 "$i/version")"
  python3 tests/file_block_handoff/audit_cascade.py "$out/$arch/cascade"
done
p=tests/evidence/proj7-small-write-rc3
python3 -m tarfile --filter data -e "$p/raw.tar.xz" "$out/bench"
python3 tests/baseline_compare/rc3_replay.py "$out/bench" | cmp - "$p/summary.txt"
echo "RC3 replay PASS $tree"
