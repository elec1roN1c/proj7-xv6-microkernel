#!/usr/bin/env bash
# Check the exported source before any demo, rebuild or evidence replay.
set -euo pipefail
index=$(realpath -m "${1:?provide a new index directory}")
cd "$(dirname "$0")/../.."
sha256sum --quiet -c SHA256SUMS
readarray -t pin < tests/evidence/proj7-acceptance-1226/version
readarray -t version < VERSION
if [[ ${#pin[@]} != 2 || ! ${pin[0]} =~ ^[a-f0-9]{40}$ || ! ${pin[1]} =~ ^[a-f0-9]{40}$ ||
      ${#version[@]} != 3 || ! ${version[0]} =~ ^revision\ [a-f0-9]{40}$ ||
      ${version[1]} != "source-tree ${pin[1]}" || ${version[2]} != "acceptance ${pin[0]}" ]]; then
  echo "VERSION does not match the acceptance record" >&2
  exit 1
fi
cat VERSION

# Rebuild the tracked tree independently of the manifest's hashes and DrvFS modes.
mkdir "$index"
export GIT_DIR="$index" GIT_WORK_TREE="$PWD" GIT_INDEX_FILE="$index/index"
git init -q --object-format=sha1
awk -F '  ' '$2 ~ /^src\// {print $2}' SHA256SUMS | git -c core.fileMode=false update-index --add --stdin
actual=$(git write-tree --prefix=src/)
if [[ $actual != "${pin[1]}" ]]; then
  echo "Source tree mismatch: reconstructed $actual, expected ${pin[1]}" >&2
  exit 1
fi
