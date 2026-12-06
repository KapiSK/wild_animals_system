#!/usr/bin/env bash
set -euo pipefail
# Called by the role-specific wrappers. SSH accounts/keys/chroots are prepared
# separately; this registers only the local importer, never changes sshd.
ROLE=$1
BASE_DIR=$2
shift 2
REPO_DIR=$(cd -- "$BASE_DIR/../.." && pwd -P)
VENV_DIR="$BASE_DIR/venv"
ENV_FILE="$BASE_DIR/.env.transfer"
SERVICE_NAME="wild-animal-$ROLE-sftp-inbox"
if [[ "$ROLE" == edge ]]; then
    API_SERVICE=wild-animal-edge-main
elif [[ "$ROLE" == cloud ]]; then
    API_SERVICE=wild-animal-server-main
else
    echo "Expected edge or cloud role" >&2; exit 1
fi
while [[ $# -gt 0 ]]; do
    case "$1" in
        --venv) VENV_DIR=${2:?}; shift 2 ;;
        --env-file) ENV_FILE=${2:?}; shift 2 ;;
        --service) SERVICE_NAME=${2:?}; shift 2 ;;
        --api-service) API_SERVICE=${2:?}; shift 2 ;;
        *) echo "Options: --venv PATH --env-file PATH --service NAME --api-service NAME" >&2; exit 1 ;;
    esac
done
[[ $EUID -eq 0 ]] || { echo 'Run with sudo' >&2; exit 1; }
SERVICE_NAME=${SERVICE_NAME%.service}
API_SERVICE=${API_SERVICE%.service}
[[ "$SERVICE_NAME" =~ ^[a-zA-Z0-9_-]+$ && "$API_SERVICE" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 1
[[ "$SERVICE_NAME" != "$API_SERVICE" ]] || { echo 'API and importer service names must differ' >&2; exit 1; }
[[ "$VENV_DIR" == /* && "$ENV_FILE" == /* ]] || { echo 'Use absolute paths' >&2; exit 1; }
[[ "$(systemctl show "$API_SERVICE.service" -p LoadState --value)" == loaded ]] || {
    echo 'Set up the local API service first' >&2; exit 1;
}
RUN_USER=$(systemctl show "$API_SERVICE.service" -p User --value)
RUN_USER=${RUN_USER:-root}
RUN_GROUP=$(systemctl show "$API_SERVICE.service" -p Group --value)
RUN_GROUP=${RUN_GROUP:-$(id -gn "$RUN_USER")}
for required in "$ENV_FILE" "$REPO_DIR/transfer_receiver.py" "$REPO_DIR/transfer_protocol.py" "$REPO_DIR/pipeline_common.py"; do
    [[ -f "$required" ]] || { echo "Missing file: $required" >&2; exit 1; }
done
# Parse dotenv without sourcing arbitrary shell code or printing credentials.
runuser -u "$RUN_USER" -- "$VENV_DIR/bin/python" - "$ENV_FILE" <<'PY'
import os, sys
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from dotenv import dotenv_values
v = dotenv_values(sys.argv[1])
assert v.get('API_TOKEN') and v['API_TOKEN'] != 'CHANGE_ME', 'Set the local API token'
root = Path(v.get('TRANSFER_ROOT', ''))
assert root.is_absolute() and root.is_dir(), 'Prepare the absolute TRANSFER_ROOT first'
assert os.access(root, os.R_OK | os.W_OK | os.X_OK), 'Importer needs access to TRANSFER_ROOT'
for name in ('incoming', 'receipts'):
    path = root / name
    assert not path.is_symlink() and path.is_dir(), 'Prepare incoming/receipts without symlinks'
    assert os.access(path, os.R_OK | os.W_OK | os.X_OK), 'Importer needs access to inbox directories'
url = urlsplit(v.get('INGEST_API_URL', 'http://127.0.0.1:8000'))
assert url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1'), 'Use the local API URL'
PY
unit_quote() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//%/%%}
    value=${value//\$/\$\$}
    printf '"%s"' "$value"
}
STAGING=$(mktemp -d)
trap 'rm -f -- "$STAGING/$SERVICE_NAME.service"; rmdir -- "$STAGING"' EXIT
cat > "$STAGING/$SERVICE_NAME.service" <<EOF
[Unit]
Description=Wild Animal $ROLE SFTP Inbox (system v2.0)
Wants=network-online.target
After=network-online.target $API_SERVICE.service

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=${REPO_DIR//%/%%}
ExecStart=$(unit_quote "$VENV_DIR/bin/python") $(unit_quote "$REPO_DIR/transfer_receiver.py") --transport sftp --role $ROLE --env-file $(unit_quote "$ENV_FILE")
Restart=on-failure
RestartSec=5
UMask=0027

[Install]
WantedBy=multi-user.target
EOF
TARGET="/etc/systemd/system/$SERVICE_NAME.service"
# An existing handover drop-in would override this unit; do not silently ignore it.
[[ ! -d "$TARGET.d" ]] || { echo "Review existing drop-ins before reinstalling: $TARGET.d" >&2; exit 1; }
systemd-analyze verify "$STAGING/$SERVICE_NAME.service"
if [[ -e "$TARGET" || -L "$TARGET" ]]; then
    cp -L --preserve=mode,timestamps -- "$TARGET" "$TARGET.before-sftp-$(date -u +%Y%m%dT%H%M%SZ)"
fi
install -m 0644 "$STAGING/$SERVICE_NAME.service" "$TARGET"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME.service"
systemctl restart "$SERVICE_NAME.service"
echo "Importer registered. Check its journal, status.json and an actual upload receipt."
echo "  journalctl -u $SERVICE_NAME.service -n 100 --no-pager"
