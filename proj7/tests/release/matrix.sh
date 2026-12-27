#!/usr/bin/env bash
# Run each make target with its own source tree, disks and serial logs.
set -euo pipefail
cd "$(dirname "$0")/../.."
sha=$(git rev-parse --verify --end-of-options "$1^{commit}")
out=$(realpath -m "$2")
mkdir "$out"
git rev-parse "$sha" "$sha:src" > "$out/version"
bash tests/check_env.sh > "$out/env.log"
git archive "$sha" Makefile src tests ':!tests/evidence' > "$out/export.tar"
git show "$sha:tests/run_all.sh" | sed -n '/^SUITES="/,/^loongarch_mount_lifecycle/p' |
  tr -d '\\"' | sed 's/SUITES=//' > "$out/list"
echo 'full-riscv full-loongarch block_svc-riscv block_svc-loongarch console_svc-riscv console_svc-loongarch service-riscv service-loongarch' >> "$out/list"
test "$(wc -w < "$out/list")" -eq 30
(
  cd "$out"
  xargs -n1 -P5 bash -euc '
    job=$0
    mkdir "$job"
    cd "$job"
    tar -xf ../export.tar
    case "$job" in
      full-*) bash tests/full_usertests.sh "${job#*-}" > run.log 2>&1;;
      *-*) bash tests/"${job%-*}"/run.sh "${job#*-}" > run.log 2>&1;;
      *) make "$job" >build.log 2>&1 && make run >run.log 2>&1 || exit 1;;
    esac
    if test -f src/fs.img && command -v fallocate >/dev/null; then
      fallocate --dig-holes src/fs.img
    fi
    echo "$job PASS" >> ../passes
  ' < list
)
python3 tests/release/verify_matrix.py "$out"
