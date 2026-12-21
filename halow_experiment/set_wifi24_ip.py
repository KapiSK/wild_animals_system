"""Configure the dedicated Aterm Ethernet profile via interactive OpenSSH."""
from pathlib import Path
import datetime
import subprocess
import sys

remote = r"""
set -eu
export LC_ALL=C
note() { echo "CHECK $*"; }
stop() { note "$*"; exit 1; }
[ "$(hostname -s)" = wifi24-rx ] || stop wrong-host
set -- $SSH_CONNECTION
note "SSH path $(ip -4 route get "$1" | head -1)"
ip -4 route get "$1" | grep -q 'dev wlan0 ' || stop not-on-wifi
note "SSH via wlan0"
old=$(nmcli -g GENERAL.CON-UUID device show eth0)
[ -n "$old" ] && [ "$old" != -- ] || stop no-ethernet
name=wifi24-aterm-static
ip -4 -o addr show dev eth0 | grep -q ' inet 192\.168\.8\.[0-9]*/24 ' || stop wrong-lan
ping -I eth0 -c 2 -W 2 192.168.8.1 >/dev/null || stop gateway-not-reachable
note "previous profile UUID $old"
if nmcli -g NAME connection show | grep -Fxq "$name"; then stop profile-already-exists; fi
if ping -I eth0 -c 3 -W 1 192.168.8.10 >/dev/null; then stop address-in-use; fi
for attempt in 1 2 3 4 5 6 7 8; do
  neighbor=$(ip -4 neigh show to 192.168.8.10 dev eth0)
  case "$neighbor" in *lladdr*|*FAILED*) break;; esac
  sleep 1
done
note "neighbor $neighbor"
case "$neighbor" in *lladdr*) stop address-in-use;; *FAILED*) :;; *) stop inconclusive-arp;; esac
sudo -v
if command -v arping >/dev/null; then
  sudo arping -D -c 3 -w 5 -I eth0 192.168.8.10 || stop arp-check-failed
fi
sudo nmcli connection add type ethernet ifname eth0 con-name "$name" connection.autoconnect no ipv4.method manual ipv4.addresses 192.168.8.10/24 ipv4.never-default yes ipv4.dad-timeout 3000 ipv6.never-default yes
rollback() {
  note "verification failed, restoring original profile"
  sudo nmcli -w 45 connection up uuid "$old" ifname eth0 && note restored
}
trap rollback EXIT
sudo nmcli -w 35 connection up id "$name" ifname eth0
ip -o -4 addr show dev eth0 | grep -q ' inet 192\.168\.8\.10/24 '
ip route get "$1" | grep -q 'dev wlan0 '
ping -I 192.168.8.10 -c 5 -W 2 192.168.8.1
sudo nmcli connection modify id "$name" connection.autoconnect yes connection.autoconnect-priority 100
trap - EXIT
note "$(ip -br -4 addr show dev eth0)"
note "$(ip -br -4 addr show dev wlan0)"
note "$(ip -4 route get 192.168.8.1 | head -1)"
note "$(nmcli -g ipv4.method,ipv4.addresses,connection.autoconnect connection show "$name" | paste -sd,)"
note verified
"""
path = Path(__file__).parent/'results'/datetime.datetime.now().strftime('wifi24-static-%Y%m%d-%H%M%S.txt')
with path.open('x',encoding='utf8') as log:
    print("Connecting",file=log,flush=True)
    process = subprocess.Popen(['ssh','-4','-tt','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8',
                                'slab@wifi24-rx.local',remote],stdout=subprocess.PIPE)
    line = bytearray()
    while chunk := process.stdout.read(1):
        sys.stdout.buffer.write(chunk)
        sys.stdout.buffer.flush()
        if chunk == b'\n':
            msg = line.decode('utf-8','replace').strip()
            if msg.startswith(('CHECK ', '5 packets transmitted', 'rtt min/avg')):
                print(msg,file=log,flush=True)
            line.clear()
        else:
            line.extend(chunk)
    code = process.wait()
    print("exit",code,file=log)
sys.exit(code)
