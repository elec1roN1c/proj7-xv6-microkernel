#!/usr/bin/env bash
# Verify the shipped evidence without rebuilding or booting a guest.
set -euo pipefail
out=$(realpath -m "${1:?provide a new output directory}")
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1
a=tests/evidence/proj7-acceptance-1226
p=tests/evidence/proj7-perf-current-1226
readarray -t pin < "$a/version"
[[ ${#pin[@]} == 2 && ${pin[0]} =~ ^[a-f0-9]{40}$ && ${pin[1]} =~ ^[a-f0-9]{40}$ ]]
mkdir "$out"
if test -f VERSION; then
  sha256sum --quiet -c SHA256SUMS
  grep -Ex 'revision [0-9a-f]{40}' VERSION
  grep -Fx "acceptance ${pin[0]}" VERSION
  grep -Fx "source-tree ${pin[1]}" VERSION
  # Rebuild the tree from the shipped source, independently of the manifest's hashes.
  (
    export GIT_DIR="$out/check.git" GIT_WORK_TREE="$PWD"
    git init -q --object-format=sha1
    awk -F '  ' '$2 ~ /^src\// {print $2}' SHA256SUMS | git -c core.fileMode=false update-index --add --stdin
    actual=$(git write-tree --prefix=src/)
    if [[ $actual != "${pin[1]}" ]]; then
      echo "Source tree mismatch: reconstructed $actual, expected ${pin[1]}" >&2
      exit 1
    fi
  )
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
python3 tests/baseline_compare/analyze_phases.py "$m/replica" --candidate "${pin[0]}" | cmp - "$p/phases.csv"
for arch in riscv loongarch; do
  python3 tests/ext2_lookup/replay_depth.py "$m/depth/$arch" >"$out/depth-$arch.txt"
  cmp "$out/depth-$arch.txt" "$m/depth/$arch/replay.txt"
  sed 's/[[:space:]]*$//' "$out/depth-$arch.txt" | cmp - "$p/depth-$arch.txt"
  sed 's/[[:space:]]*$//' "$m/depth/$arch/samples.csv" | cmp - "$p/depth-$arch.csv"
done
echo "Delivery PASS ${pin[0]} ${pin[1]}"
