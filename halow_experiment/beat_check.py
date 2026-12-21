"""Check the lab BeatCraft Pi clock and HaLow RSSI via its wired SSH address."""
import subprocess
from pathlib import Path
import time
import sys

probe = """
set -eu
test "$(hostname -s)" = ec-test
export PATH="$PATH:/usr/sbin:/sbin"
date -u
timedatectl show -p NTPSynchronized -p NTP || true
command -v iw || true
iw dev wlan0 link || true
iw dev wlan0 station dump || true
cat /proc/net/wireless || true
if test -x "$HOME/nrc_pkg/script/cli_app"; then
  cd "$HOME/nrc_pkg/script"
  timeout 5 ./cli_app show ap 0 || true
fi
echo CLOCK-READY
read -r now
python3 -c 'import sys,time; d=float(sys.argv[1])-time.time(); print("Offset before (s)",d); sys.exit(0 if 2 < d < 604800 else 1)' "$now" && sudo -n date -u -s "@$now" || true
echo CLOCK-RESULT $(date +%s.%N)
"""
if __name__ == "__main__":
    path = Path(__file__).parent/"results"/time.strftime("beat-check-%Y%m%d-%H%M%S.txt")
    with path.open("x",encoding="utf-8") as f:
        p = subprocess.Popen(["ssh","-T","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=7",
                              "slab@169.254.160.79",probe],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        for line in p.stdout:
            text=line.decode("utf-8","replace").strip()
            if text=="CLOCK-READY":
                p.stdin.write(f"{time.time():.6f}\n".encode())
                p.stdin.flush()
            if text.startswith("CLOCK-RESULT "):
                text += " PC-Pi seconds: %.3f" % (time.time()-float(text.split()[1]))
            print(text,file=f,flush=True)
            print(text)
        print("exit",p.wait(),file=f)
