#!/usr/bin/env bash
# Verify the shipped evidence without rebuilding or booting a guest.
set -euo pipefail
out=$(realpath -m "${1:?provide a new output directory}")
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1
a=tests/evidence/proj7-acceptance-1226
p=tests/evidence/proj7-perf-current-1226
r=tests/evidence/proj7-rc3
readarray -t pin < "$r/version"
[[ ${#pin[@]} == 2 && ${pin[0]} =~ ^[a-f0-9]{40}$ && ${pin[1]} =~ ^[a-f0-9]{40}$ ]]
mkdir "$out"
if test -f VERSION; then
  bash tests/release/check_export.sh "$out/check.git"
else
  test "$(git rev-parse HEAD:src)" = "${pin[1]}"
  git diff --quiet HEAD -- src
fi
sha256sum -c tests/release/archives.sha256
d="$out/acceptance"
m="$out/performance"
python3 -m tarfile --filter data -e "$a/dual.tar.xz" "$d"
cmp "$a/version" "$d/matrix/version"
bash tests/release/replay.sh "$d" >"$out/acceptance.log"
tail -1 "$out/acceptance.log"
python3 tests/release/story.py "$d" --check

python3 -m tarfile --filter data -e "$a/stream-traces.tar.xz" "$out/stream"
(cd "$out/stream" && sha256sum --quiet -c SHA256SUMS)
cmp "$a/version" "$out/stream/version"
python3 tests/stream_write/replay_trace.py "$out/stream"

python3 -m tarfile --filter data -e "$p/dual.tar.xz" "$m"
(cd "$m" && sha256sum --quiet -c SHA256SUMS)
sed -n '2,3p' "$m/environment" | cmp - "$a/version"
cmp "$a/version" "$m/replica/version"
git hash-object tests/baseline_compare/{run,write_phases}.py | cmp - "$m/replica/probes"
python3 tests/baseline_compare/verify_run.py "$m"
python3 tests/baseline_compare/analyze.py "$m/root" | cmp - "$p/root.csv"
python3 tests/baseline_compare/analyze.py "$m/replica/root" | cmp - "$p/repeat.csv"
python3 tests/baseline_compare/analyze_growth.py "$m/growth" | cmp - "$p/growth.csv"
python3 tests/baseline_compare/analyze_phases.py "$m/replica" --candidate "$(head -1 "$a/version")" | cmp - "$p/phases.csv"
for arch in riscv loongarch; do
  python3 tests/ext2_lookup/replay_depth.py "$m/depth/$arch" >"$out/depth-$arch.txt"
  cmp "$out/depth-$arch.txt" "$m/depth/$arch/replay.txt"
  sed 's/[[:space:]]*$//' "$out/depth-$arch.txt" | cmp - "$p/depth-$arch.txt"
  sed 's/[[:space:]]*$//' "$m/depth/$arch/samples.csv" | cmp - "$p/depth-$arch.csv"
done
s=tests/evidence/proj7-same-write-1227
python3 -m tarfile --filter data -e "$s/dual.tar.xz" "$out/same"
python3 tests/integration/same_write.py "$out/same" | tee "$out/same.txt"
cmp "$s/summary.txt" "$out/same.txt"
python3 tests/release/same_story.py --check
python3 tests/release/rev5/run.py
python3 tests/evidence/proj7-pair-control-1227/check.py
bash tests/release/replay_rc3.sh "$out/rc3"
echo "Delivery PASS ${pin[0]} ${pin[1]}"
