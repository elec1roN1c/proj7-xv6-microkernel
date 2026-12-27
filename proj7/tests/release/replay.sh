#!/usr/bin/env bash
# Replay a verified, extracted evidence directory. No Git, emulation or rebuild.
set -euo pipefail
out=$(realpath "$1")
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1
(cd "$out" && sha256sum --quiet -c SHA256SUMS)
python3 tests/release/verify_matrix.py "$out/matrix"
sha=$(head -1 "$out/matrix/version")
pin=tests/evidence/proj7-acceptance-1226/version
current=0
overwrite_args=()
if [[ $sha = "$(head -1 "$pin")" || -d "$out/footprint/riscv/placement" ]]; then
  current=1
  overwrite_args=(--claims)
  cmp "$pin" "$out/matrix/version"
  cmp "$pin" "$out/paired/version"
  cmp "$pin" "$out/demo.version"
  test "$(tail -1 "$out/harness")" = "$(tail -1 "$pin")"
  test "$(grep -c '^PASS: five embedded images match' "$out/images.log")" = 2
  for arch in riscv loongarch; do
    cmp "$pin" "$out/footprint/$arch/placement/revision"
    grep -Fx "$arch three volumes, block service replacement and cold boot PASS" "$out/demo.log"
    for stage in irq slots readcache volume compact geometry orphan; do
      test -s "$out/footprint/$arch/$stage/revision"
    done
    for case in directories proposals lookup namespace placement topology capacity inodes \
                stream contract exec lines redo-growth redo-extent cascade; do
      test "$(cat "$out/$arch/$case/revision.txt")" = "$sha $arch"
    done
    test "$(cat "$out/$arch/map/revision.txt")" = "$sha $arch candidate"
    for case in stall stall-page; do
      test "$(cat "$out/$arch/$case/revision.txt")" = "$sha $arch 3"
    done
    python3 tests/capacity/audit_dirs.py "$out/$arch/directories"
    python3 tests/capacity/audit_proposals.py "$out/$arch/proposals"
    python3 tests/ext2_lookup/test_walk.py "$out/$arch/lookup"
    python3 tests/service/test_fat32_read_route.py "$out/$arch/files"
    grep -Fxq "ValueError: path walk failed" "$out/failures/$arch.log"
    grep -Eq '^lookup denied [0-9]+$' "$out/failures/$arch/lookup/kernel-lookup.log"
    grep -Fxq 'EXIT:1' "$out/failures/$arch.log"
    for sub in pressure topology placement namespace/slots.txt stream/append.txt stream/spans.txt; do
      test -e "$out/$arch/$sub"
    done
    test -s "$out/runs/$arch/revision"
    test -s "$out/paired/$arch/slots.log"
  done
  python3 tests/fs_model/test_audit.py "$out/model/riscv/14029-8"
fi
for arch in riscv loongarch; do
  d="$out/$arch"
  test "$(cat "$d/revision.txt")" = "$arch $sha"
  test "$(cat "$d/root/candidate.txt")" = "$sha"
  grep -Fx "$arch integration checks PASS. See files/routes.csv for service coverage." "$d.log"
  python3 tests/service/audit_root_write.py "$d/root/before" before
  python3 tests/service/audit_root_write.py "$d/root/observed" commit
  python3 tests/service/audit_root_write.py "$d/root/ack" ack
  python3 tests/ext2_lookup/audit.py "$d/lookup"
  python3 tests/ext2_user_map/test_trace.py "$d/map"
  python3 tests/integration/check_ext2_boundary.py "$d/map"
  python3 tests/stream_write/audit.py "$d/stream"
  if test -f "$d/stream/spans.txt" || test -f "$d/files/spans.txt"; then
    cmp "$d/stream/spans.txt" "$d/files/spans.txt"
    python3 tests/service/check_overwrite_route.py "$d/files"
    python3 tests/ext2_overwrite/audit.py "$arch" "$sha" "$d" "${overwrite_args[@]}"
  fi
  python3 tests/namespace/audit.py "$d/namespace"
  if test -e "$d/namespace/slots.txt" || test -d "$d/placement"; then
    test "$(cat "$d/namespace/revision.txt")" = "$sha $arch"
    test "$(cat "$d/placement/revision.txt")" = "$sha $arch"
    python3 tests/namespace/policy_audit.py "$d/placement"
  fi
  if grep -Fxq "$arch topology check" "$d.log" || test -d "$d/topology"; then
    test "$(cat "$d/topology/revision.txt")" = "$sha $arch"
    for t in "$d"/topology*; do
      if [[ $t = */topology-control ]]; then
        grep -Fx "topology control 2 hidden then visible" "$t/live.log"
        grep -Fx "topology control 3 hidden then visible" "$t/live.log"
        grep -Fx "topology control PASS" "$t/live.log"
      else
        grep -Fx "topology checked 2 aliases sibling nested races 8" "$t/live.log"
        grep -Fx "topology checked 3 aliases sibling nested races 8" "$t/live.log"
        grep -Fx "topology check PASS" "$t/live.log"
      fi
      if grep -Eq 'FAIL|panic:|kerneltrap' "$t/live.log"; then exit 1; fi
    done
  fi
  python3 tests/capacity/audit.py "$d/capacity"
  python3 tests/capacity/audit.py "$d/inodes"
  python3 tests/file_block_handoff/audit_cascade.py "$d/cascade"
  python3 tests/file_block_handoff/test_cascade.py "$d/cascade"
  python3 tests/redo_growth/audit.py "$d/redo-growth"
  if test -f "$d/stream/append.txt"; then
    grep -Fx "capacity page refused without new bytes" "$d/capacity/reject.log"
    python3 tests/redo_growth/audit.py "$d/redo-extent"
  fi
  PYTHONPATH=tests python3 - "$d" <<'PY'
from pathlib import Path
import sys
from integration.run_two_writers import WINDOWS, audit
from stall.run import audit as check_stall
from ipc.pressure import audit as check_pressure
d = Path(sys.argv[1])
if (d / "pressure").exists():
    if (d / "pressure/revision").read_text().split() != (d / "revision.txt").read_text().split() + ["check"]:
        raise ValueError("pressure revision")
    check_pressure(d / "pressure")
    control = d / "pressure-control"
    if control.is_dir():
        if (control / "revision").read_text().split() != [d.name, "448b3f2234e2fd54dd776f55c60f17ca3dcdd9a9", "control"]:
            raise ValueError("unexpected pre-optimization control")
        check_pressure(control)
check_stall(d / "stall")
if (d / "stream/append.txt").exists():
    check_stall(d / "stall-page", page=True)
    for extra in sorted(d.glob("stall-page-*")):
        check_stall(extra, page=True)
for mode in ("separate", "shared"):
    for target, window in [(0, "normal")] + [(i, w) for i in (1, 2) for w in WINDOWS]:
        case = d / "writers" / f"{mode}-{target}-{window}"
        audit(d.name, None, case, mode, target, window, (case / "run.log").read_text())
print(d.name, "both writers, offsets, cutpoints and cold reads PASS")
PY
done
if test -d "$out/paired"; then
  cmp "$out/matrix/version" "$out/paired/version"
  python3 tests/integration/replay_pair.py "$out/paired"
fi
if test -d "$out/footprint"; then
  last=ipc
  for variant in irq slots readcache volume compact geometry orphan placement; do
    if test -d "$out/footprint/riscv/$variant"; then last=$variant; fi
  done
  for arch in riscv loongarch; do
    test "$(tail -1 "$out/footprint/$arch/$last/revision")" = "$(tail -1 "$out/matrix/version")"
  done
  python3 tests/release/footprint.py "$out/footprint" |
    cmp - <(sed '$d' "$out/footprint.log")
fi
if test -d "$out/footprint/riscv/slots" || test -d "$out/procslots"; then
  for arch in riscv loongarch; do
    test "$(cat "$out/procslots/$arch/after/revision")" = "$sha"
    test "$(cat "$out/model/$arch/revision")" = "$sha"
  done
  test "$(cat "$out/handoff/revision")" = "$sha"
  python3 tests/ipc/procslots.py "$out/procslots"
  python3 tests/block_svc/handoff.py "$out/handoff"
  python3 tests/fs_model/audit.py --full "$out/model/riscv" "$out/model/loongarch"
fi
if test -d "$out/footprint/riscv/readcache" || test -d "$out/readcache"; then
  for arch in riscv loongarch; do
    test "$(cat "$out/readcache/$arch/after/revision")" = "$sha"
  done
  python3 tests/read_path/cache.py "$out/readcache"
fi
if test -d "$out/footprint/riscv/volume" || test -d "$out/volume"; then
  for arch in riscv loongarch; do
    test "$(cat "$out/volume/$arch/after/revision")" = "$sha"
    files="$out/$arch/files"
    grep -Fxq "candidate=$sha" "$files/revision.txt"
    grep -Fxq "arch=$arch" "$files/revision.txt"
    grep -Eq '^route fs [0-9]+ [0-9]+ 13 3 ' "$files/kernel-route-fat32-cold.txt"
    python3 tests/service/check_fat32_read_route.py "$files"
  done
  python3 tests/namespace/probe.py "$out/volume"
fi
if test -d "$out/footprint/riscv/compact" || test -d "$out/unoptimized"; then
  for arch in riscv loongarch; do
    test "$(cat "$out/unoptimized/$arch/after/revision")" = \
         "$(head -1 "$out/footprint/$arch/volume/revision")"
  done
  python3 tests/namespace/probe.py "$out/unoptimized"
fi
if test -d "$out/footprint/riscv/geometry" || test -d "$out/geometry"; then
  test "$(cat "$out/geometry/revision")" = "$sha"
  python3 tests/block_svc/geometry.py "$out/geometry"
fi
if test -d "$out/footprint/riscv/orphan" || test -d "$out/orphans"; then
  for arch in riscv loongarch; do
    for path in "orphans/$arch/after" "wide/$arch/after" "incident/$arch" "cost/$arch"; do
      test "$(cat "$out/$path/revision")" = "$sha"
    done
  done
  python3 tests/fat_orphans/run.py "$out/orphans"
  python3 tests/fat_orphans/wide.py "$out/wide"
  python3 tests/fat_orphans/incident.py "$out/incident"
  python3 tests/fat_orphans/cost.py "$out/cost"
  if test -f "$out/cost/riscv/tree" || test -d "$out/runs"; then
    for arch in riscv loongarch; do
      test "$(cat "$out/runs/$arch/revision")" = "$sha"
      test "$(cat "$out/cost/$arch/tree")" = "$(tail -1 "$out/matrix/version")"
    done
    python3 tests/fat_orphans/runs.py "$out/runs"
  fi
  # The old release includes a specific failed audit and an interrupted
  # model run. They only belong to the revision that produced them.
  if (( ! current )); then
    PYTHONPATH=tests python3 - "$out" <<'PY'
from pathlib import Path
import sys
from service.fat_snapshot import FatImage
from stream_write.audit import require

root = Path(sys.argv[1])
for arch in ("riscv", "loongarch"):
    case = root / "controls" / arch
    control = (root / "wide" / arch / "before/revision").read_text().strip()
    require((case / "revision.txt").read_text().split() == [control, arch], "control revision")
    driver = (case / f"gate52-{arch}.log").read_text()
    require("ValueError: ns end 2 -1 2" in driver and driver.endswith("EXIT:1\n"), "first failure")
    require("ns refused tombstone\nns end 2 -1 2\n" in (case / "fault.log").read_text(), "intent")
    require("mount: failed\n$ " in (case / "cursor.log").read_text(), "old cursor rejection")
    old = FatImage(case / "cursor.gz").data
    new = FatImage(root / "orphans" / arch / "after/clearing-tail/reject.gz").data
    changed = [i//1024 for i in range(0, len(old), 1024) if old[i:i+1024] != new[i:i+1024]]
    require(changed == [15, 16, 528], "unexpected cursor control")
    print(arch, "original failed audit retained, old cursor changed blocks", changed)
PY
    test "$(cat "$out/interrupted/revision")" = "$sha"
    python3 tests/fs_model/restart.py "$out/interrupted" "$out/restored"
  fi
elif test -d "$out/footprint/riscv/geometry" || test -d "$out/geometry"; then
  test "$(cat "$out/interrupted/revision")" = "$sha"
  python3 tests/fs_model/restart.py "$out/interrupted" "$out/restored"
  test "$(cat "$out/incidents/fat/revision")" = "$sha"
  python3 tests/fs_model/lost.py "$out/incidents" "$out/disks"
  for n in 1 2 3; do
    test "$(cat "$out/repeats/$n/loongarch/revision")" = "$sha"
    test -f "$out/repeats/$n/loongarch/14029-3/live.log"
    python3 tests/fs_model/audit.py "$out/repeats/$n/loongarch"
  done
fi
echo "Replay PASS $sha"
