#!/usr/bin/env bash
# Check a disposable subset of an export, even after regenerating its manifest.
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/fixture"
awk -F '  ' '$2 ~ /^(VERSION$|src\/|tests\/release\/|tests\/service\/audit_root_write\.py$|tests\/evidence\/proj7-acceptance-1226\/version$)/ {print $2}' SHA256SUMS > "$work/files"
tar -cf - -T "$work/files" | tar -xf - -C "$work/fixture"
cd "$work/fixture"
export PYTHONDONTWRITEBYTECODE=1

check_rejection() {
  if "${@:3}" > "$work/log" 2>&1 || ! grep -Fq "$2" "$work/log"; then
    cat "$work/log" >&2
    exit 1
  fi
  echo "$1 rejected"
}

chmod +x src/kernel/file.c
xargs -d '\n' sha256sum < "$work/files" > SHA256SUMS
bash tests/release/check_export.sh "$work/control.git"
cp src/kernel/file.c "$work/original.c"
printf '\n' >> src/kernel/file.c
xargs -d '\n' sha256sum < "$work/files" > SHA256SUMS
reason='Source tree mismatch: reconstructed'
check_rejection verify "$reason" bash tests/release/verify_delivery.sh "$work/verify"
check_rejection story "$reason" python3 tests/release/story.py "$work/story" --run
for mode in demo incident matrix integration model; do
  check_rejection "$mode" "$reason" bash tests/release/from-export.sh "$mode" "$work/$mode"
done

cp "$work/original.c" src/kernel/file.c
extra=$(tail -1 VERSION)
printf '%s\n' "$extra" >> VERSION
xargs -d '\n' sha256sum < "$work/files" > SHA256SUMS
check_rejection duplicate 'VERSION does not match' bash tests/release/check_export.sh "$work/duplicate.git"
