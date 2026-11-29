#!/usr/bin/env bash
set -Eeuo pipefail

PANEL_PORT="${PANEL_PORT:-$(sed -n 's/^PANEL_PORT=//p' /etc/codex-vpn-panel.env 2>/dev/null | tr -dc '0-9' || true)}"
PANEL_PORT="${PANEL_PORT:-1111}"
SSTP_PORT="${SSTP_PORT:-$(sed -n 's/^SSTP_PORT=//p' /etc/codex-vpn-panel.env 2>/dev/null | tr -dc '0-9' || true)}"

failed=0
check_service() {
  if systemctl is-active --quiet "$1"; then
    printf '[OK] service %s\n' "$1"
  else
    printf '[FAIL] service %s\n' "$1"
    failed=1
  fi
}

check_port() {
  local kind="$1" port="$2"
  local try
  for try in {1..10}; do
    if ss -H -ln"$kind" | awk '{print $4}' | grep -Eq "(^|:)${port}$"; then
      printf '[OK] %s port %s\n' "$kind" "$port"
      return
    fi
    sleep 1
  done
  printf '[FAIL] %s port %s\n' "$kind" "$port"
  failed=1
}

check_service vpn-panel
check_service openvpn-server@codex6
check_service openvpn-server@codexudp
check_service strongswan-starter
check_service xl2tpd
if [[ -n "$SSTP_PORT" ]]; then
  check_service codex-sstp
  check_port t "$SSTP_PORT"
fi
check_port t "$PANEL_PORT"
check_port t 11941
check_port u 11942
check_port u 1701

if curl -fsS --max-time 5 "http://127.0.0.1:${PANEL_PORT}/healthz" >/dev/null; then
  printf '[OK] panel API\n'
else
  printf '[FAIL] panel API\n'
  failed=1
fi
exit "$failed"

