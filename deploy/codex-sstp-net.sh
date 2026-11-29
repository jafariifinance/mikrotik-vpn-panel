#!/bin/sh
set -eu
sysctl -w net.ipv4.ip_forward=1 >/dev/null
wan_if=$(ip -4 route show default | awk 'NR == 1 { print $5 }')
test -n "$wan_if"
iptables -C FORWARD -s 10.93.0.0/24 -j ACCEPT 2>/dev/null || iptables -A FORWARD -s 10.93.0.0/24 -j ACCEPT
iptables -C FORWARD -d 10.93.0.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT 2>/dev/null || iptables -A FORWARD -d 10.93.0.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -t nat -C POSTROUTING -s 10.93.0.0/24 -o "$wan_if" -j MASQUERADE 2>/dev/null || iptables -t nat -A POSTROUTING -s 10.93.0.0/24 -o "$wan_if" -j MASQUERADE
