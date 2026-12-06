#!/bin/bash
set -euo pipefail

# Run from the directory containing wild_animals_system:
# sudo bash "wild_animals_system/system v2.0/KD_pi_server/setup_pi_services.sh"
if [ "$EUID" -ne 0 ]; then
    echo "Please run with sudo." >&2
    exit 1
fi

BASE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd -- "$BASE_DIR/../.." && pwd -P)
VENV_DIR="$BASE_DIR/venv"
RUN_USER=${RUN_USER:-${SUDO_USER:-root}}
RUN_GROUP=$(id -gn "$RUN_USER")
SERVICE_NAME=wild-animal-edge-main
INBOX_NAME=wild-animal-edge-sftp-inbox

for required in "$BASE_DIR/main.py" "$BASE_DIR/requirements.txt" "$BASE_DIR/constraints-pi-cpu.txt" "$REPO_DIR/pipeline_common.py" "$REPO_DIR/transfer_receiver.py" "$REPO_DIR/transfer_protocol.py" "$REPO_DIR/file_transfer.py"; do
    if [ ! -f "$required" ]; then
        echo "Missing required file: $required" >&2
        exit 1
    fi
done

# Quote tokenized systemd values (ExecStart/Environment), not WorkingDirectory.
unit_quote() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//%/%%}
    printf '"%s"' "$value"
}

apt-get update
apt-get install -y python3-pip python3-venv python3-opencv python3-numpy libgl1 libglib2.0-0
if [ ! -x "$VENV_DIR/bin/python" ]; then
    sudo -u "$RUN_USER" python3 -m venv --system-site-packages "$VENV_DIR"
fi
# Keep large temporary downloads on the checkout filesystem, not /tmp (tmpfs).
PIP_TEMP_DIR="$BASE_DIR/.pip-tmp"
sudo -u "$RUN_USER" mkdir -p "$PIP_TEMP_DIR"
pip_install() {
    sudo -u "$RUN_USER" env TMPDIR="$PIP_TEMP_DIR" \
        "$VENV_DIR/bin/python" -m pip install --no-cache-dir "$@"
}
pip_install --upgrade pip
# Install from the official CPU index before Ultralytics resolves torch.
# Exact +cpu constraints prevent subsequent resolution from selecting CUDA wheels.
pip_install --index-url https://download.pytorch.org/whl/cpu \
    --only-binary=:all: -c "$BASE_DIR/constraints-pi-cpu.txt" torch torchvision
pip_install -c "$BASE_DIR/constraints-pi-cpu.txt" -r "$BASE_DIR/requirements.txt"
sudo -u "$RUN_USER" "$VENV_DIR/bin/python" -c \
    'import torch, torchvision; assert torch.version.cuda is None, "Expected CPU-only PyTorch"; print("PyTorch:", torch.__version__, "TorchVision:", torchvision.__version__)'


# Preserve existing settings. The default model lives at repository-root/models.
if [ ! -f "$BASE_DIR/.env" ]; then
    TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
    (
        umask 077
        cat > "$BASE_DIR/.env" <<EOF
API_TOKEN=$TOKEN
LOCAL_MODE=True
CLOUD_TRANSFER_MODE=http
EDGE_MODEL_PATH=../../models/best.onnx
MIN_FREE_MB=64
EOF
    )
    chown "$RUN_USER:$RUN_GROUP" "$BASE_DIR/.env"
fi

cat > "/etc/systemd/system/$SERVICE_NAME.service" <<EOF
[Unit]
Description=Wild Animal Edge API (system v2.0)
Wants=network-online.target
After=network-online.target

[Service]
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=${BASE_DIR//%/%%}
Environment=$(unit_quote "PYTHONPATH=$REPO_DIR")
ExecStart=$(unit_quote "$VENV_DIR/bin/python") -m uvicorn main:app --host 0.0.0.0 --port 8000
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# OpenSSH accounts, keys and inbox permissions are configured separately.
# Register the importer only when its explicit settings are present.
INBOX_READY=false
if [ -f "$BASE_DIR/.env.transfer" ]; then
    cat > "/etc/systemd/system/$INBOX_NAME.service" <<EOF
[Unit]
Description=Wild Animal Camera SFTP Inbox (system v2.0)
Wants=network-online.target
After=network-online.target $SERVICE_NAME.service

[Service]
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=${REPO_DIR//%/%%}
ExecStart=$(unit_quote "$VENV_DIR/bin/python") $(unit_quote "$REPO_DIR/transfer_receiver.py") --transport sftp --role edge --env-file $(unit_quote "$BASE_DIR/.env.transfer")
Restart=on-failure
RestartSec=5
UMask=0027

[Install]
WantedBy=multi-user.target
EOF
    INBOX_READY=true
fi

# WorkingDirectory is a single raw path: spaces are literal; quotes are not stripped.
# Validate with the target systemd parser before enabling/restarting services.
UNIT_FILES=("/etc/systemd/system/$SERVICE_NAME.service")
if [ "$INBOX_READY" = true ]; then
    UNIT_FILES+=("/etc/systemd/system/$INBOX_NAME.service")
fi
systemd-analyze verify "${UNIT_FILES[@]}"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME.service"
systemctl restart "$SERVICE_NAME.service"
if [ "$INBOX_READY" = true ]; then
    systemctl enable "$INBOX_NAME.service"
    systemctl restart "$INBOX_NAME.service"
else
    echo "SFTP importer skipped: configure $BASE_DIR/.env.transfer, then rerun."
fi

echo "Services configured. API/model readiness must be checked separately:"
echo "  curl --fail http://127.0.0.1:8000/healthz"
echo "  journalctl -u $SERVICE_NAME.service -n 50 --no-pager"
echo "API settings: $BASE_DIR/.env"
echo "Model default: $REPO_DIR/models/best.onnx (provide your trained model)."
