#!/bin/bash
set -euo pipefail

# system v2.0のクラウドAPIと、設定済みSFTP importerを登録する。
# 既存環境のディレクトリ移行には migrate_production.sh を使用する。

if [ "$EUID" -ne 0 ]; then
  echo "Please run as root (use sudo)"
  exit 1
fi

# 実行ユーザーの取得
RUN_USER=${RUN_USER:-${SUDO_USER:-root}}
RUN_GROUP=$(id -gn "$RUN_USER")
BASE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
REPO_DIR=$(cd -- "$BASE_DIR/../.." && pwd -P)
MAIN_SERVICE=${SERVICE_NAME:-wild-animal-server-main}
[[ "$MAIN_SERVICE" =~ ^[a-zA-Z0-9_-]+$ ]] || exit 1
if [[ "$MAIN_SERVICE" == wild-animal-server-main ]]; then
    INBOX_NAME=${INBOX_SERVICE:-wild-animal-cloud-sftp-inbox}
else
    INBOX_NAME=${INBOX_SERVICE:-$MAIN_SERVICE-sftp-inbox}
fi
[[ ! -d "/etc/systemd/system/$MAIN_SERVICE.service.d" ]] || {
    echo 'Existing API drop-ins found. Use migrate_production.sh or review the existing deployment.' >&2
    exit 1
}
unit_quote() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//%/%%}
    value=${value//\$/\$\$}
    printf '"%s"' "$value"
}
for required in "$BASE_DIR/server.py" "$BASE_DIR/monitoring.py" "$BASE_DIR/ui/monitor.html" "$BASE_DIR/video_receipts.py" "$BASE_DIR/requirements.txt" "$REPO_DIR/pipeline_common.py" "$REPO_DIR/node_health.py" "$REPO_DIR/transfer_receiver.py" "$REPO_DIR/transfer_protocol.py"; do
    [[ -f "$required" ]] || { echo "Missing file: $required" >&2; exit 1; }
done

echo "=== Setup Cloud Services (this checkout only) ==="

setup_service() {
    BASE_DIR=$1
    SERVICE_NAME=$2
    PORT=$3
    
    VENV_DIR="$BASE_DIR/venv"
    SERVICE_PATH="/etc/systemd/system/$SERVICE_NAME.service"

    echo "Configuring $SERVICE_NAME..."

    # ディレクトリが存在しない場合はスキップ
    if [ ! -d "$BASE_DIR" ]; then
        echo "Warning: $BASE_DIR does not exist. Skipping $SERVICE_NAME."
        return
    fi

    # venvの確認と作成
    if [ ! -d "$VENV_DIR" ]; then
        echo "Creating venv for $BASE_DIR..."
        sudo -u "$RUN_USER" python3 -m venv "$VENV_DIR"
    fi
    
    # 依存関係のインストール
    echo "Installing requirements for $BASE_DIR..."
    sudo -u "$RUN_USER" "$VENV_DIR/bin/python" -m pip install --upgrade pip
    sudo -u "$RUN_USER" "$VENV_DIR/bin/python" -m pip install -r "$BASE_DIR/requirements.txt"

    # .envがなければ作成
    if [ ! -f "$BASE_DIR/.env" ]; then
        echo "Creating .env (PORT=$PORT); configure credentials before production use"
        TOKEN=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
        umask 077
        cat <<EOF > "$BASE_DIR/.env"
PORT=$PORT
API_TOKEN=$TOKEN
EOF
        chown "$RUN_USER:$RUN_GROUP" "$BASE_DIR/.env"
        umask 022
    fi

    # サービスファイルの生成
    cat <<EOF > "$SERVICE_PATH"
[Unit]
Description=Wild Animal Cloud API (system v2.0)
After=network.target

[Service]
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=${BASE_DIR//%/%%}
ExecStart=$(unit_quote "$VENV_DIR/bin/python") $(unit_quote "$BASE_DIR/server.py")
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

    echo "Created: $SERVICE_PATH"
    systemd-analyze verify "$SERVICE_PATH"
}

# このチェックアウトだけを構築する。既存.envのPORT・認証情報は維持する。
setup_service "$BASE_DIR" "$MAIN_SERVICE" "${PORT:-8000}"

echo "Reloading systemd daemon..."
systemctl daemon-reload

echo "Enabling and Starting services..."
systemctl enable "$MAIN_SERVICE.service"
systemctl restart "$MAIN_SERVICE.service"
if [[ -f "$BASE_DIR/.env.transfer" ]]; then
    bash "$BASE_DIR/setup_sftp_inbox.sh" --api-service "$MAIN_SERVICE" --service "$INBOX_NAME"
else
    echo "Configure .env.transfer and SSH accounts, then run setup_sftp_inbox.sh."
fi

echo "=== Complete ==="
echo "Status Check:"
echo "sudo systemctl status $MAIN_SERVICE.service"
