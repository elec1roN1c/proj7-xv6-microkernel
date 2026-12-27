#!/usr/bin/env bash
# Run the same git-archive based harness from a ZIP, without remote history.
set -euo pipefail
cd "$(dirname "$0")/../.."
case ${1-} in
  demo|integration|matrix|model|incident) ;;
  *) echo "usage: bash tests/release/from-export.sh demo|integration|matrix|model|incident NEW_OUTPUT" >&2; exit 2 ;;
esac
export PYTHONDONTWRITEBYTECODE=1
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
bash tests/release/check_export.sh "$work/check.git"
out=$(realpath -m "$2")
if [[ $1 = demo ]]; then
  python3 tests/release/demo.py "$out"
  exit 0
fi

# Only recorded inputs are copied, even if make has been run in the export.
mkdir "$out"
awk -F '  ' '$2 ~ /^(Makefile$|src\/|tests\/)/ && $2 !~ /^tests\/evidence\// {print $2}' SHA256SUMS |
  tar -cf - -T - | tar -xf - -C "$work"
tree=$(awk '$1 == "source-tree" {print $2}' VERSION)
cp VERSION "$out/"
cd "$work"
git init --quiet --object-format=sha1
git add -f Makefile tests
# DrvFS can mark every ZIP entry executable. The shipped src tree has only 100644 files.
git -c core.fileMode=false add -f src
git -c user.name="Export verification" -c user.email="offline@example.invalid" \
  commit -qm "Local verification snapshot without project history"
actual=$(git rev-parse HEAD:src)
if [[ $actual != "$tree" ]]; then
  echo "Source tree mismatch: reconstructed $actual, expected $tree" >&2
  exit 1
fi
echo "Verified source tree $tree, temporary local commit $(git rev-parse HEAD)"
if [[ $1 = matrix ]]; then
  bash tests/release/matrix.sh HEAD "$out/matrix"
elif [[ $1 = incident ]]; then
  python3 tests/fat_orphans/incident.py "$out" --build HEAD
elif [[ $1 = model ]]; then
  for arch in riscv loongarch; do
    python3 tests/fs_model/run.py "$arch" HEAD "$out/$arch"
  done
  python3 tests/fs_model/audit.py --full "$out/riscv" "$out/loongarch"
else
  for arch in riscv loongarch; do
    python3 tests/integration/run.py "$arch" HEAD "$out/$arch" --ack --two-writers
  done
fi
