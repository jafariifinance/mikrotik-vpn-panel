#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo 'Run as root (sudo bash ...)' >&2
  exit 1
fi

DOMAIN="${VPN_DOMAIN:-}"
PANEL_PORT="${PANEL_PORT:-1111}"
ROUTER_HOST="${ROUTER_HOST:-10.77.0.1}"
ROUTER_USER="${ROUTER_USER:-admin}"
ROUTER_PASSWORD="${ROUTER_PASSWORD:-}"
LAN_SUBNET="${LAN_SUBNET:-10.77.0.0/24}"
WAN_INTERFACE="${WAN_INTERFACE:-ether2}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --panel-port) PANEL_PORT="${2:-}"; shift 2 ;;
    --router-host) ROUTER_HOST="${2:-}"; shift 2 ;;
    --router-user) ROUTER_USER="${2:-}"; shift 2 ;;
    --router-password) ROUTER_PASSWORD="${2:-}"; shift 2 ;;
    --lan-subnet) LAN_SUBNET="${2:-}"; shift 2 ;;
    --wan-interface) WAN_INTERFACE="${2:-}"; shift 2 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "$DOMAIN" || ! "$DOMAIN" =~ ^[A-Za-z0-9.-]+$ ]]; then
  echo 'A valid --domain is required.' >&2
  exit 2
fi
if [[ ! "$PANEL_PORT" =~ ^[0-9]+$ ]] || (( PANEL_PORT < 1 || PANEL_PORT > 65535 )); then
  echo 'Invalid panel port.' >&2
  exit 2
fi
if [[ ! "$LAN_SUBNET" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/24$ ]]; then
  echo 'LAN subnet must be an IPv4 /24 such as 10.77.0.0/24.' >&2
  exit 2
fi
if [[ ! "$WAN_INTERFACE" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo 'Invalid WAN interface name.' >&2
  exit 2
fi

rand() { (set +o pipefail; tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-14}"); }
PANEL_USER="${PANEL_USER:-admin}"
PANEL_PASSWORD="${PANEL_PASSWORD:-$(rand 14)}"
VPN_USER="${VPN_USER:-vpnuser}"
VPN_PASSWORD="${VPN_PASSWORD:-$(rand 14)}"
IPSEC_PSK="${IPSEC_PSK:-$(rand 18)}"
[[ "$PANEL_USER" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo 'Panel username must use lowercase letters, numbers, _ or -.' >&2; exit 2; }
[[ "$VPN_USER" =~ ^[a-z_][a-z0-9_-]*$ ]] || { echo 'VPN username must use lowercase letters, numbers, _ or -.' >&2; exit 2; }
for value in "$PANEL_USER" "$PANEL_PASSWORD" "$VPN_USER" "$VPN_PASSWORD" "$IPSEC_PSK"; do
  [[ -n "$value" && "$value" != *$'\n'* && "$value" != *$'\r'* ]] || { echo 'Credentials cannot be empty or contain a newline.' >&2; exit 2; }
done

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y --no-install-recommends openvpn easy-rsa strongswan xl2tpd ppp libpam-pwdfile qrencode python3 curl iptables-persistent ca-certificates unzip

install -d -m 700 /etc/openvpn/codex-pki /etc/openvpn/server /etc/openvpn/ccd /opt/codex-vpn-panel

if [[ ! -s /etc/openvpn/codex-pki/ca.crt || ! -s /etc/openvpn/codex-pki/server.crt ]]; then
  work=$(mktemp -d)
  cp -a /usr/share/easy-rsa/. "$work/"
  pushd "$work" >/dev/null
  EASYRSA_BATCH=1 EASYRSA_PKI="$work/pki" ./easyrsa init-pki
  EASYRSA_BATCH=1 EASYRSA_PKI="$work/pki" EASYRSA_REQ_CN="Codex VPN CA" ./easyrsa build-ca nopass
  EASYRSA_BATCH=1 EASYRSA_PKI="$work/pki" ./easyrsa build-server-full server nopass
  EASYRSA_BATCH=1 EASYRSA_PKI="$work/pki" ./easyrsa gen-dh
  openvpn --genkey secret "$work/pki/ta.key"
  install -m 600 "$work/pki/private/ca.key" /etc/openvpn/codex-pki/ca.key
  install -m 600 "$work/pki/private/server.key" /etc/openvpn/codex-pki/server.key
  install -m 644 "$work/pki/ca.crt" /etc/openvpn/codex-pki/ca.crt
  install -m 644 "$work/pki/issued/server.crt" /etc/openvpn/codex-pki/server.crt
  install -m 644 "$work/pki/dh.pem" /etc/openvpn/codex-pki/dh.pem
  install -m 600 "$work/pki/ta.key" /etc/openvpn/codex-pki/ta.key
  popd >/dev/null
  rm -rf -- "$work"
fi

PAM_PLUGIN=$(find /usr/lib -type f -name 'openvpn-plugin-auth-pam.so' -print -quit)
[[ -n "$PAM_PLUGIN" ]] || { echo 'OpenVPN PAM plugin not found.' >&2; exit 1; }

write_openvpn_config() {
  local path="$1" proto="$2" port="$3" dev="$4" subnet="$5"
  cat >"$path" <<EOF
port $port
proto $proto
dev $dev
topology subnet
server $subnet 255.255.255.0
ca /etc/openvpn/codex-pki/ca.crt
cert /etc/openvpn/codex-pki/server.crt
key /etc/openvpn/codex-pki/server.key
dh /etc/openvpn/codex-pki/dh.pem
verify-client-cert none
username-as-common-name
plugin $PAM_PLUGIN login
auth SHA1
cipher AES-128-CBC
data-ciphers AES-128-GCM:AES-128-CBC
data-ciphers-fallback AES-128-CBC
tls-version-min 1.2
keepalive 10 60
persist-key
persist-tun
user nobody
group nogroup
push "redirect-gateway def1 bypass-dhcp"
push "dhcp-option DNS 1.1.1.1"
push "dhcp-option DNS 8.8.8.8"
status /run/openvpn-server/${dev}.status 10
verb 3
EOF
}
write_openvpn_config /etc/openvpn/server/codex6.conf tcp-server 11941 tun0 10.90.0.0
write_openvpn_config /etc/openvpn/server/codexudp.conf udp 11942 tun1 10.91.0.0
LAN_NETWORK="${LAN_SUBNET%/*}"
cat >>/etc/openvpn/server/codex6.conf <<EOF
client-config-dir /etc/openvpn/ccd
route $LAN_NETWORK 255.255.255.0
EOF

touch /etc/openvpn/codex6-users /etc/openvpn/codex6-credentials
chmod 600 /etc/openvpn/codex6-users /etc/openvpn/codex6-credentials
if ! id "$VPN_USER" >/dev/null 2>&1; then
  useradd --no-create-home --shell /usr/sbin/nologin "$VPN_USER"
fi
printf '%s:%s\n' "$VPN_USER" "$VPN_PASSWORD" | chpasswd
grep -qxF "$VPN_USER" /etc/openvpn/codex6-users || printf '%s\n' "$VPN_USER" >> /etc/openvpn/codex6-users
awk -F '\t' -v u="$VPN_USER" '$1 != u' /etc/openvpn/codex6-credentials > /tmp/codex-creds
printf '%s\t%s\n' "$VPN_USER" "$VPN_PASSWORD" >> /tmp/codex-creds
install -m 600 /tmp/codex-creds /etc/openvpn/codex6-credentials
rm -f /tmp/codex-creds
cat >/etc/openvpn/ccd/"$VPN_USER" <<EOF
ifconfig-push 10.90.0.2 255.255.255.0
iroute $LAN_NETWORK 255.255.255.0
EOF
chmod 600 /etc/openvpn/ccd/"$VPN_USER"

cat >/etc/ipsec.conf <<'EOF'
config setup
    uniqueids=no

conn L2TP-PSK
    type=transport
    keyexchange=ikev1
    authby=secret
    rekey=no
    left=%defaultroute
    leftprotoport=17/1701
    right=%any
    rightprotoport=17/%any
    auto=add
    dpdaction=clear
    dpddelay=30s
    dpdtimeout=120s
    ike=aes128-sha1-modp2048,aes128-sha1-modp1024,3des-sha1-modp1024!
    esp=aes128-sha1-modp1024,aes128-sha1,3des-sha1-modp1024,3des-sha1!
EOF
printf '%%any %%any : PSK "%s"\n' "$IPSEC_PSK" >/etc/ipsec.secrets
chmod 600 /etc/ipsec.secrets

cat >/etc/xl2tpd/xl2tpd.conf <<'EOF'
[global]
port = 1701

[lns default]
ip range = 10.92.0.10-10.92.0.250
local ip = 10.92.0.1
require chap = no
refuse pap = yes
require authentication = yes
name = codex-l2tp
pppoptfile = /etc/ppp/options.xl2tpd
length bit = yes
EOF
cat >/etc/ppp/options.xl2tpd <<'EOF'
ipcp-accept-local
ipcp-accept-remote
refuse-eap
refuse-pap
refuse-chap
refuse-mschap
require-mschap-v2
noccp
auth
mtu 1400
mru 1400
proxyarp
lcp-echo-interval 30
lcp-echo-failure 4
connect-delay 5000
ms-dns 1.1.1.1
ms-dns 8.8.8.8
EOF
touch /etc/ppp/chap-secrets
awk -v u="$VPN_USER" '$1 != u' /etc/ppp/chap-secrets >/tmp/codex-chap
printf '%s * %s *\n' "$VPN_USER" "$VPN_PASSWORD" >>/tmp/codex-chap
install -m 600 /tmp/codex-chap /etc/ppp/chap-secrets
rm -f /tmp/codex-chap

cat >/etc/sysctl.d/99-codex-vpn.conf <<'EOF'
net.ipv4.ip_forward=1
net.ipv4.conf.all.accept_redirects=0
net.ipv4.conf.all.send_redirects=0
net.ipv4.conf.default.accept_redirects=0
net.ipv4.conf.default.send_redirects=0
EOF
sysctl --system >/dev/null
WAN_IF=$(ip -4 route show default | awk 'NR==1{print $5}')
for subnet in 10.90.0.0/24 10.91.0.0/24 10.92.0.0/24; do
  iptables -C FORWARD -s "$subnet" -j ACCEPT 2>/dev/null || iptables -A FORWARD -s "$subnet" -j ACCEPT
  iptables -t nat -C POSTROUTING -s "$subnet" -o "$WAN_IF" -j MASQUERADE 2>/dev/null || iptables -t nat -A POSTROUTING -s "$subnet" -o "$WAN_IF" -j MASQUERADE
done
iptables -t mangle -C FORWARD -o ppp+ -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu 2>/dev/null || iptables -t mangle -A FORWARD -o ppp+ -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
iptables -t mangle -C FORWARD -i ppp+ -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu 2>/dev/null || iptables -t mangle -A FORWARD -i ppp+ -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
netfilter-persistent save >/dev/null

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
SOURCE_BASE="$SCRIPT_DIR"
if [[ ! -f "$SOURCE_BASE/vpn_panel_server.py" ]]; then
  SOURCE_BASE=$(mktemp -d)
  base="https://raw.githubusercontent.com/jafariifinance/mikrotik-vpn-panel/main"
  for file in vpn_panel_server.py vpn_panel.html panel_extra.js codex-log-guard.sh healthcheck.sh; do
    curl -fsSL "$base/$file" -o "$SOURCE_BASE/$file"
  done
  install -d "$SOURCE_BASE/routeros"
  curl -fsSL "$base/routeros/mikrotik-template.rsc" -o "$SOURCE_BASE/routeros/mikrotik-template.rsc"
fi
install -m 644 "$SOURCE_BASE/vpn_panel_server.py" /opt/codex-vpn-panel/vpn_panel_server.py
install -m 644 "$SOURCE_BASE/vpn_panel.html" /opt/codex-vpn-panel/vpn_panel.html
install -m 644 "$SOURCE_BASE/panel_extra.js" /opt/codex-vpn-panel/panel_extra.js
install -m 755 "$SOURCE_BASE/codex-log-guard.sh" /usr/local/sbin/codex-log-guard.sh
install -m 755 "$SOURCE_BASE/healthcheck.sh" /usr/local/sbin/codex-vpn-healthcheck

env_quote() {
  local value="$1"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  printf '"%s"' "$value"
}
{
  printf 'PANEL_USER=%s\n' "$(env_quote "$PANEL_USER")"
  printf 'PANEL_PASSWORD=%s\n' "$(env_quote "$PANEL_PASSWORD")"
  printf 'PANEL_PORT=%s\n' "$PANEL_PORT"
  printf 'PANEL_LOCAL_SERVER=1\n'
  printf 'VPN_DOMAIN=%s\n' "$(env_quote "$DOMAIN")"
  printf 'ROUTER_HOST=%s\n' "$(env_quote "$ROUTER_HOST")"
  printf 'ROUTER_API_PORT=8728\n'
  printf 'ROUTER_USER=%s\n' "$(env_quote "$ROUTER_USER")"
  printf 'ROUTER_PASSWORD=%s\n' "$(env_quote "$ROUTER_PASSWORD")"
} >/etc/codex-vpn-panel.env
chmod 600 /etc/codex-vpn-panel.env

VPN_DOMAIN="$DOMAIN" VPN_USER="$VPN_USER" VPN_PASSWORD="$VPN_PASSWORD" IPSEC_PSK="$IPSEC_PSK" LAN_SUBNET="$LAN_SUBNET" WAN_INTERFACE="$WAN_INTERFACE" SOURCE_BASE="$SOURCE_BASE" python3 - <<'PY'
import os
from pathlib import Path

def ros(value: str) -> str:
    return value.replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$')

template = Path(os.environ['SOURCE_BASE'], 'routeros', 'mikrotik-template.rsc').read_text(encoding='utf-8')
values = {
    'VPN_DOMAIN': os.environ['VPN_DOMAIN'],
    'VPN_USER': os.environ['VPN_USER'],
    'VPN_PASSWORD': os.environ['VPN_PASSWORD'],
    'IPSEC_PSK': os.environ['IPSEC_PSK'],
    'LAN_SUBNET': os.environ['LAN_SUBNET'],
    'WAN_INTERFACE': os.environ['WAN_INTERFACE'],
}
for key, value in values.items():
    template = template.replace('{{' + key + '}}', ros(value))
Path('/root/mikrotik-setup.rsc').write_text(template, encoding='utf-8')
PY
chmod 600 /root/mikrotik-setup.rsc

cat >/etc/systemd/system/vpn-panel.service <<'EOF'
[Unit]
Description=Codex VPN management panel
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/codex-vpn-panel
EnvironmentFile=/etc/codex-vpn-panel.env
ExecStart=/usr/bin/python3 /opt/codex-vpn-panel/vpn_panel_server.py
Restart=always
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
cat >/etc/systemd/system/codex-log-guard.service <<'EOF'
[Unit]
Description=Keep server logs below 500 MB

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/codex-log-guard.sh
EOF
cat >/etc/systemd/system/codex-log-guard.timer <<'EOF'
[Unit]
Description=Periodic log size guard

[Timer]
OnBootSec=5min
OnUnitActiveSec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF
install -d -m 755 /etc/systemd/journald.conf.d
cat >/etc/systemd/journald.conf.d/90-codex-limit.conf <<'EOF'
[Journal]
SystemMaxUse=450M
RuntimeMaxUse=100M
MaxRetentionSec=7day
EOF

systemctl daemon-reload
systemctl restart systemd-journald
systemctl enable openvpn-server@codex6 openvpn-server@codexudp strongswan-starter xl2tpd vpn-panel codex-log-guard.timer
systemctl restart openvpn-server@codex6 openvpn-server@codexudp strongswan-starter xl2tpd vpn-panel
systemctl start codex-log-guard.timer
sleep 2

cat >/root/codex-vpn-install-info.txt <<EOF
VPN Panel installation
Domain: $DOMAIN
Panel: http://$DOMAIN:$PANEL_PORT/
Panel username: $PANEL_USER
Panel password: $PANEL_PASSWORD
Default VPN username: $VPN_USER
Default VPN password: $VPN_PASSWORD
L2TP/IPsec PSK: $IPSEC_PSK
OpenVPN UDP: $DOMAIN:11942
OpenVPN TCP backup: $DOMAIN:11941
L2TP ports: UDP 500, 4500, 1701
Config: /etc/codex-vpn-panel.env
Health check: /usr/local/sbin/codex-vpn-healthcheck
MikroTik ready-to-paste script: /root/mikrotik-setup.rsc
EOF
chmod 600 /root/codex-vpn-install-info.txt

PANEL_USER="$PANEL_USER" PANEL_PASSWORD="$PANEL_PASSWORD" /usr/local/sbin/codex-vpn-healthcheck
echo
cat /root/codex-vpn-install-info.txt


