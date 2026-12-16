#!/bin/sh
# NetMind AI QoS helper for OpenWrt.
#
# Installs per-IP traffic shaping with tc/HTB on the WAN interface.
# Download shaping uses an IFB device (ingress redirect); upload shaping uses
# the WAN egress qdisc.
#
# Install:
#   scp netmind-qos.sh root@192.168.1.1:/usr/libexec/netmind/qos.sh
#   ssh root@192.168.1.1 'chmod +x /usr/libexec/netmind/qos.sh'
#   ssh root@192.168.1.1 'opkg update && opkg install tc ip-full kmod-ifb'
#
# The NetMind AI OpenWrt adapter calls:
#   qos.sh set <mac> <ip> <download_mbps> <upload_mbps>   (0 = unlimited)
#   qos.sh priority <mac> <ip> <low|normal|high>
#
# WARNING: this replaces the root qdisc on the WAN interface. Remove existing
# SQM/qosify rules first, or set WAN below to the interface you want to shape.

set -eu

STATE_DIR=/etc/netmind
LIMITS_FILE="$STATE_DIR/limits"
PRIO_FILE="$STATE_DIR/priority"
WAN="${WAN:-$(ip route show default 2>/dev/null | awk '/default/ {print $5; exit}')}"
IFB=ifb0

if [ -z "${WAN:-}" ]; then
  echo "netmind-qos: cannot find the WAN interface" >&2
  exit 1
fi

mkdir -p "$STATE_DIR"
touch "$LIMITS_FILE" "$PRIO_FILE"

cmd="$1"; shift || true

save_limit() {
  mac="$1"; ip="$2"; dl="$3"; ul="$4"
  grep -v "^$mac " "$LIMITS_FILE" > "$LIMITS_FILE.tmp" || true
  if [ "$dl" != "0" ] || [ "$ul" != "0" ]; then
    echo "$mac $ip $dl $ul" >> "$LIMITS_FILE.tmp"
  fi
  mv "$LIMITS_FILE.tmp" "$LIMITS_FILE"
}

save_priority() {
  mac="$1"; prio="$2"
  grep -v "^$mac " "$PRIO_FILE" > "$PRIO_FILE.tmp" || true
  echo "$mac $prio" >> "$PRIO_FILE.tmp"
  mv "$PRIO_FILE.tmp" "$PRIO_FILE"
}

prio_number() {
  case "$1" in
    high) echo 1 ;;
    low) echo 7 ;;
    *) echo 4 ;;
  esac
}

ip_to_id() {
  echo "$1" | awk -F. '{printf "%d", ($1*16777216)+($2*65536)+($3*256)+$4}'
}

rebuild() {
  # Clear old shaping (best effort).
  tc qdisc del dev "$WAN" root 2>/dev/null || true
  tc qdisc del dev "$WAN" ingress 2>/dev/null || true
  tc qdisc del dev "$IFB" root 2>/dev/null || true

  total_dl=0
  total_ul=0
  while read -r mac ip dl ul; do
    [ -z "${ip:-}" ] && continue
    total_dl=$((total_dl + dl))
    total_ul=$((total_ul + ul))
  done < "$LIMITS_FILE"

  [ "$total_ul" -lt 1 ] && total_ul=100
  [ "$total_dl" -lt 1 ] && total_dl=100

  if [ -s "$LIMITS_FILE" ]; then
    # Upload: shape egress on WAN by source IP.
    tc qdisc add dev "$WAN" root handle 1: htb default 999
    tc class add dev "$WAN" parent 1: classid 1:1 htb rate "${total_ul}mbit" ceil "${total_ul}mbit"
    tc class add dev "$WAN" parent 1:1 classid 1:999 htb rate "${total_ul}mbit" ceil "${total_ul}mbit" prio 4

    modprobe ifb numifbs=1 2>/dev/null || true
    ip link set "$IFB" up 2>/dev/null || true
    tc qdisc add dev "$WAN" handle ffff: ingress
    tc filter add dev "$WAN" parent ffff: protocol ip u32 match u32 0 0 \
      action mirred egress redirect dev "$IFB"
    tc qdisc add dev "$IFB" root handle 2: htb default 999
    tc class add dev "$IFB" parent 2: classid 2:1 htb rate "${total_dl}mbit" ceil "${total_dl}mbit"
    tc class add dev "$IFB" parent 2:1 classid 2:999 htb rate "${total_dl}mbit" ceil "${total_dl}mbit" prio 4

    while read -r mac ip dl ul; do
      [ -z "${ip:-}" ] && continue
      prio=$(prio_number "$(awk -v m="$mac" '$1==m {print $2}' "$PRIO_FILE" 2>/dev/null || echo normal)")
      id=$(ip_to_id "$ip")

      if [ "$ul" -gt 0 ]; then
        tc class add dev "$WAN" parent 1:1 classid "1:$id" htb rate "${ul}mbit" ceil "${ul}mbit" prio "$prio"
        tc filter add dev "$WAN" parent 1: protocol ip prio 1 u32 \
          match ip src "$ip/32" flowid "1:$id"
      fi
      if [ "$dl" -gt 0 ]; then
        tc class add dev "$IFB" parent 2:1 classid "2:$id" htb rate "${dl}mbit" ceil "${dl}mbit" prio "$prio"
        tc filter add dev "$IFB" parent 2: protocol ip prio 1 u32 \
          match ip dst "$ip/32" flowid "2:$id"
      fi
    done < "$LIMITS_FILE"
  fi
  echo "netmind-qos: shaping rebuilt on $WAN (${total_dl} Mbps down / ${total_ul} Mbps up allocated)"
}

case "$cmd" in
  set)
    mac="${1:?mac}"; ip="${2:?ip}"; dl="${3:-0}"; ul="${4:-0}"
    save_limit "$mac" "$ip" "$dl" "$ul"
    rebuild
    ;;
  clear)
    mac="${1:?mac}"
    grep -v "^$mac " "$LIMITS_FILE" > "$LIMITS_FILE.tmp" || true
    mv "$LIMITS_FILE.tmp" "$LIMITS_FILE"
    rebuild
    ;;
  priority)
    mac="${1:?mac}"; ip="${2:?ip}"; level="${3:-normal}"
    save_priority "$mac" "$level"
    rebuild
    ;;
  status)
    echo "WAN=$WAN"
    echo "--- limits ---"; cat "$LIMITS_FILE"
    echo "--- priority ---"; cat "$PRIO_FILE"
    tc class show dev "$WAN" 2>/dev/null || true
    ;;
  *)
    echo "usage: $0 {set <mac> <ip> <dl_mbps> <ul_mbps>|clear <mac>|priority <mac> <ip> <level>|status}" >&2
    exit 2
    ;;
esac
