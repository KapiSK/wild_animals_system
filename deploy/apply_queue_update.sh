#!/usr/bin/env bash
# Stage with pipeline_common.py, transfer_receiver.py and test_queue_priority.py.
# Run as the service user. Only systemctl needs sudo.
set -euo pipefail
umask 077
stage=$(cd "$(dirname "$0")" && pwd -P)
mode=${1:---check}
case "$mode" in
  --check|--apply|--rollback) ;;
  *) echo 'Use --check, --apply or --rollback' >&2; exit 2 ;;
esac
case "$(hostname -s)" in
  edge) api=wild-animal-edge-main; inbox=wild-animal-edge-sftp-inbox ;;
  kd01-rp4) api=kd-edge; inbox=wild-animal-camera-inbox ;;
  wild-animal-test) api=wild-animal-server-local; inbox=wild-animal-cloud-sftp-inbox-local ;;
  vm-316348d4-1b) api=wild-animal-server-main; inbox=wild-animal-cloud-sftp-inbox ;;
  *) echo 'Unknown server' >&2; exit 1 ;;
esac
root=$(systemctl show "$inbox" -p WorkingDirectory --value)
[[ "$root" = /* && "$root" != / && "$root" != "$stage" && -w "$root" ]]
[[ "$(systemctl show "$api" -p User --value)" = "$(id -un)" ]]
pid=$(systemctl show "$api" -p MainPID --value)
read -r -d '' py < "/proc/$pid/cmdline"
[[ "$py" == "$root/"* && -x "$py" ]]
files=(pipeline_common.py)
units=("$api.service")
if [[ $api == kd-edge ]]; then
    files+=(transfer_receiver.py)
    units+=("$inbox.service")
fi
cd "$stage"
sha256sum -c SHA256SUMS
backup="$stage/previous"
for f in "${files[@]}"; do
    [[ -f "$root/$f" && ! -L "$root/$f" ]]
    current=$(sha256sum "$root/$f" | cut -d' ' -f1)
    if [[ $mode == --rollback ]]; then
        [[ -f "$backup/$f" ]] && cmp -s "$root/$f" "$stage/$f" || exit 1
    elif [[ $f == pipeline_common.py ]]; then
        [[ $current == 3451bfdc5b0d44a155f40624ef03ffa1382b243a611e7d0da41bcbfb307a9927 ||
           $current == 2314edf33a603d570949cfa2f9ddef2186f01616cbb35cbf57a5c51e45d172b8 ]] ||
            { echo "Unexpected deployed version of $f"; exit 1; }
    else
        [[ $current == 5c6a693a17d53f951d03847ab7aeb7354edcd3d3b683d2e24122784e464a427d ]] ||
            { echo "Unexpected deployed version of $f"; exit 1; }
    fi
done
health() {
    "$py" - "$1" <<'PY'
import json,sys,urllib.request
with urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=5) as r:
    data=json.load(r)
if data.get('status')!='ok': sys.exit(1)
if sys.argv[1]=='idle' and any(j['state']=='working' for j in data['queue']):
    sys.exit('Active jobs; retry during idle period')
PY
}
echo "$mode $root ${units[*]}"
if [[ $mode != --rollback ]]; then
    PYTHONPATH="$stage:$root" "$py" -B -m unittest test_queue_priority
    PYTHONPATH="$stage:$root" "$py" -B transfer_receiver.py --help >/dev/null
    health idle
    if [[ $mode == --check ]]; then exit 0; fi
fi
if [[ -t 0 ]]; then sudo -v; fi
for unit in "${units[@]}"; do
    sudo -n -l /usr/bin/systemctl restart "$unit" >/dev/null
done
install_files() {
    local f tmp
    for f in "${files[@]}"; do
        tmp=$(mktemp "$root/.queue-update.XXXXXXXX") || return 1
        cp -- "$1/$f" "$tmp" && chmod --reference="$root/$f" "$tmp" &&
            mv -T -- "$tmp" "$root/$f" || return 1
    done
}
restart_and_check() {
    local unit n
    for unit in "${units[@]}"; do
        sudo -n /usr/bin/systemctl restart "$unit" || return 1
    done
    for n in {1..60}; do
        if systemctl is-active --quiet "$api" && systemctl is-active --quiet "$inbox" &&
           health ready 2>/dev/null; then return 0; fi
        sleep 2
    done
    return 1
}
if [[ $mode == --rollback ]]; then
    install_files "$backup"
    restart_and_check
    if [[ -f "$backup/was-disabled" ]]; then sudo -n systemctl disable kd-edge.service; fi
    exit 0
fi
mkdir "$backup"
for f in "${files[@]}"; do cp -p "$root/$f" "$backup/$f"; done
if [[ $api == kd-edge && $(systemctl is-enabled kd-edge.service) == disabled ]]; then
    touch "$backup/was-disabled"
fi
if ! install_files "$stage" || ! restart_and_check; then
    echo 'Update failed. Restoring previous files.' >&2
    install_files "$backup"
    restart_and_check
    exit 1
fi
if [[ -f "$backup/was-disabled" ]]; then sudo -n systemctl enable kd-edge.service; fi
echo "Active. Backup: $backup"
