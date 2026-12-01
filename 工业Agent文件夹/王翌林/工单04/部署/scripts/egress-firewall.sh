#!/usr/bin/env bash
# 由管理员在Docker宿主机显式执行；参数为允许访问的内网IPv4:端口，默认拒绝其他egress。
set -euo pipefail
[[ $EUID -eq 0 && $# -gt 0 ]] || { echo '用法: sudo bash scripts/egress-firewall.sh 10.1.1.2:8000 10.2.1.2:443' >&2; exit 1; }
command -v iptables >/dev/null
iptables -nL DOCKER-USER >/dev/null
iptables -N WO04-EGRESS 2>/dev/null || true
iptables -F WO04-EGRESS
iptables -A WO04-EGRESS -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
for target in "$@"; do
  [[ "$target" =~ ^(10\.[0-9.]+|192\.168\.[0-9.]+|172\.(1[6-9]|2[0-9]|3[01])\.[0-9.]+):[0-9]+$ ]] || { echo '仅允许RFC1918 IPv4:端口' >&2; exit 1; }
  iptables -A WO04-EGRESS -d "${target%:*}" -p tcp --dport "${target##*:}" -j ACCEPT
done
iptables -A WO04-EGRESS -j REJECT
iptables -C DOCKER-USER -s 172.30.84.0/24 -j WO04-EGRESS 2>/dev/null || iptables -I DOCKER-USER 1 -s 172.30.84.0/24 -j WO04-EGRESS
echo '规则已应用；重启持久化由宿主机防火墙管理，禁止未经核验启用IPv6出口。'
