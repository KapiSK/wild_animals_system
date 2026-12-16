#!/usr/bin/env bash
set -euo pipefail
# Register this checkout only; preserve the existing service's state directory.
[[ $EUID -eq 0 ]] || { echo 'Run with sudo' >&2; exit 1; }
BASE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd -- "$BASE_DIR/../.." && pwd -P)
SERVICE_NAME=${SERVICE_NAME:-satos-integration-main}
[[ "$SERVICE_NAME" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 1
TARGET="/etc/systemd/system/$SERVICE_NAME.service"
[[ ! -d "$TARGET.d" ]] || { echo 'Review existing service drop-ins before setup' >&2; exit 1; }
OLD_STATE=$(systemctl show "$SERVICE_NAME.service" -p WorkingDirectory --value)
OLD_USER=$(systemctl show "$SERVICE_NAME.service" -p User --value)
STATE_DIR=${STATE_DIR:-${OLD_STATE:-$BASE_DIR}}
RUN_USER=${RUN_USER:-${OLD_USER:-${SUDO_USER:-root}}}
RUN_GROUP=$(id -gn "$RUN_USER")
VENV_DIR=${VENV_DIR:-$BASE_DIR/venv-sftp}
[[ "$STATE_DIR" == /* && -d "$STATE_DIR" && "$VENV_DIR" == /* ]] || exit 1
for name in pipeline_common.py node_health.py transfer_protocol.py file_transfer.py; do
    [[ -f "$REPO_DIR/$name" ]] || { echo "Missing $REPO_DIR/$name" >&2; exit 1; }
done
[[ -f "$STATE_DIR/.env" ]] || {
    echo "Prepare $STATE_DIR/.env with existing Gmail settings and .env.sftp.example first." >&2; exit 1;
}
if [[ ! -e "$VENV_DIR" ]]; then
    runuser -u "$RUN_USER" -- python3 -m venv "$VENV_DIR"
fi
runuser -u "$RUN_USER" -- "$VENV_DIR/bin/python" -m pip install -r "$BASE_DIR/requirements.txt"
# Validate configuration as the service user, without printing credentials.
runuser -u "$RUN_USER" -- "$VENV_DIR/bin/python" - "$BASE_DIR" "$STATE_DIR" <<'PY'
import os, sys
from pathlib import Path
from dotenv import load_dotenv
sys.path.insert(0, sys.argv[1])
os.chdir(sys.argv[2])
load_dotenv(Path(sys.argv[2]) / '.env')
from gmail_image_saver import Config, resolve_ffmpeg_path
from file_transfer import config_from_env, validate_config
config = Config.from_env()
resolve_ffmpeg_path(config.ffmpeg_path)
if config.cloud_transfer_mode == 'sftp':
    import paramiko
    validate_config(config_from_env())
PY
unit_quote() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//%/%%}
    printf '"%s"' "$value"
}
exec_quote() {
    local value=$1
    value=${value//\$/\$\$}
    unit_quote "$value"
}
STAGING=$(mktemp -d)
trap 'rm -f -- "$STAGING/$SERVICE_NAME.service"; rmdir -- "$STAGING"' EXIT
cat > "$STAGING/$SERVICE_NAME.service" <<EOF
[Unit]
Description=Satos Integration Server (system v2.0)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=${STATE_DIR//%/%%}
ExecStart=$(exec_quote "$VENV_DIR/bin/python") $(exec_quote "$BASE_DIR/gmail_image_saver.py")
Environment=$(unit_quote "WILD_ANIMAL_STATE_DIR=$STATE_DIR")
Restart=always
RestartSec=10
UMask=0027

[Install]
WantedBy=multi-user.target
EOF
systemd-analyze verify "$STAGING/$SERVICE_NAME.service"
if [[ -e "$TARGET" || -L "$TARGET" ]]; then
    cp -L --preserve=mode,timestamps -- "$TARGET" "$TARGET.before-sftp-$(date -u +%Y%m%dT%H%M%SZ)"
fi
install -m 0644 "$STAGING/$SERVICE_NAME.service" "$TARGET"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME.service"
systemctl restart "$SERVICE_NAME.service"
echo "Check: journalctl -u $SERVICE_NAME.service -n 100 --no-pager"
echo "State directory retained: $STATE_DIR"
