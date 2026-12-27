#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../proj7"
test -f VERSION && test -f SHA256SUMS
log="../交付复核-$(date +%Y%m%d-%H%M%S).log"
docker run --pull=never --network none --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/xv6:ro" -w /xv6 --tmpfs /tmp:rw,exec,size=3200m \
  -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 proj7-xv6-dev:dedsec-1227-rc1-ready \
  bash tests/release/verify_delivery.sh /tmp/verify 2>&1 | tee "$log"
grep -q '^Delivery PASS 5795bdfdc6c0e1e5f87145f52e3d8780ea09ada9 9ad1476bcc9cbbc63a8cd4ce11600367bd33cfcd$' "$log"
