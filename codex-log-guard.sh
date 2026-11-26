#!/bin/sh
set -eu
limit=$((500*1024*1024))
total=$(du -sb /var/log /var/lib/systemd/journal 2>/dev/null | awk '{s+=$1} END{print s+0}')
if [ "$total" -gt "$limit" ]; then
  journalctl --rotate || true
  journalctl --vacuum-size=1K || true
  find /var/log -type f \( -name '*.log' -o -name '*.log.*' \) -exec truncate -s 0 {} \; 2>/dev/null || true
fi

