# KD_edge_cam → KD_pi_server のSFTP連携

使用基板は **XIAO ESP32S3 Plus**（ユーザー確認済み）。
OV5640を直接配線し、撮影・SD保存はユーザー環境で動作確認済み。SFTP連携の実機確認は別途行う。
この手順の対象ソフトウェアはSFTP対応の `KD_edge_cam/esp/camera`。
`camera_s3_plus` は別系統のHTTP実装であり、現時点ではこのSFTP手順の対象外。
両スケッチは `CAMERA_MODEL_XIAO_ESP32S3` を選択し、SD・PIC接続用のGPIO割り当ても一致している。
既存配線を維持する。撮影・保存の動作実績とSFTP対応版の実機検証完了は区別する。

## データの流れ

1. カメラがPiのOpenSSHへ公開鍵認証で接続する。
2. `/transfer/incoming/<token>.data` に画像・ログを置き、最後に `<token>.ready` を公開する。
3. リポジトリ直下の `transfer_receiver.py` がサイズとSHA-256を検証する。
4. Pi内部の `/upload` または `/esp_log` APIへデータを渡す。
5. APIの永続保存確認後、`receipts/<token>.json` を公開する。
6. カメラが受領通知を照合して送信済みと判断する。Piでは既存の推論キューが処理を続ける。

成功通知は推論完了ではなく、Piへの保存完了を意味する。PiのAPI停止中や受信エラー時は成功通知を出さず、転送ファイルを残す。
Piからクラウドへの画像・稼働通知もSFTPに対応しています。送信設定は
[SFTP導入手順](../../deploy/SFTP_DEPLOYMENT.md) を参照してください。satosの導入手順も同資料から参照できます。
カメラ→Piだけを先に確認する場合は `LOCAL_MODE=True` でクラウド送信を保留します。

## 1. PiのAPI

この例ではチェックアウト先を `/opt/wild_animals`、APIと受信処理の実行ユーザーを `wildcam` とする。実際のパス・既存ユーザーに読み替える。
`KD_pi_server` だけではなく、直上の `pipeline_common.py` と `transfer_receiver.py` も配置する。

```bash
cd /opt/wild_animals/KD_pi_server
python3 -m venv venv
venv/bin/pip install -r requirements.txt
```

`.env` に以下を設定する。既存ファイルがあれば必要な項目だけ追記・更新する。

```dotenv
API_TOKEN=ここに受信処理と共通のトークン
LOCAL_MODE=True
CLOUD_TRANSFER_MODE=http
EDGE_MODEL_PATH=/opt/wild_animals/models/best.onnx
MIN_FREE_MB=64
```

`EDGE_MODEL_PATH` には用意した推論モデルを指定する。現在の既定は `best.onnx` であり、YOLOv8モデルの自動ダウンロードを前提にしない。

```bash
venv/bin/python -m uvicorn main:app --host 0.0.0.0 --port 8000
# 別端末で確認
curl --fail http://127.0.0.1:8000/healthz
```

`LOCAL_MODE=True` ではクラウド送信を保留するため、送信対象画像のキューは保持される。
既存 `setup_pi_services.sh` は旧ディレクトリと旧環境変数を参照するため、この配置にはそのまま使用しない。

## 2. SSHと保存先

OpenSSHサーバーとmDNSを用意する。

```bash
sudo apt-get install openssh-server avahi-daemon
sudo systemctl enable --now ssh avahi-daemon
```

以下はユーザー・グループが未作成の場合の例。`wildcam` はAPI実行用の既存ユーザーとする。

```bash
sudo groupadd camera-transfer
sudo useradd -M -g camera-transfer -d /transfer -s /usr/sbin/nologin camera-upload
sudo usermod -aG camera-transfer wildcam
sudo install -d -o root -g root -m 0755 /srv/wild-animals-camera-sftp
sudo install -d -o wildcam -g camera-transfer -m 2750 /srv/wild-animals-camera-sftp/transfer
sudo install -d -o wildcam -g camera-transfer -m 2770 /srv/wild-animals-camera-sftp/transfer/incoming
sudo install -d -o wildcam -g camera-transfer -m 2750 /srv/wild-animals-camera-sftp/transfer/receipts
sudo install -d -o root -g root -m 0755 /etc/ssh/authorized_keys
```

カメラ用のED25519鍵を作成し、秘密鍵をSDカードの `/ssh/camera_ed25519` に配置する。
公開鍵だけをPiの `/etc/ssh/authorized_keys/camera-upload` へ配置する（root所有、0644）。

`/etc/ssh/sshd_config.d/camera-upload.conf` の設定例：

```text
Match User camera-upload
    ChrootDirectory /srv/wild-animals-camera-sftp
    ForceCommand internal-sftp -u 0027
    AuthorizedKeysFile /etc/ssh/authorized_keys/%u
    AuthenticationMethods publickey
    PasswordAuthentication no
    AllowTcpForwarding no
    X11Forwarding no
    PermitTTY no
Match all
```

```bash
sudo sshd -t
sudo systemctl reload ssh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
```

最後のコマンドで得たSHA256指紋を、カメラ設定に転記する。

## 3. 受信プロセス

`KD_pi_server/.env.sftp-inbox.example` を `.env.transfer` にコピーし、`API_TOKEN` をAPIの `.env` と一致させる。
`TRANSFER_ROOT` はPi上の実パス、カメラの `CAMERA_SFTP_REMOTE_ROOT` はchroot内の `/transfer` なので混同しない。

```bash
cd /opt/wild_animals
"system v2.0/KD_pi_server/venv/bin/python" transfer_receiver.py --transport sftp --role edge --env-file "system v2.0/KD_pi_server/.env.transfer"
```

APIサービス登録後、`sudo bash "system v2.0/KD_pi_server/setup_sftp_inbox.sh"` でサービス化できます。
移行済みのvenv・旧設定を指定するオプションは上記のSFTP導入手順を参照してください。
APIも別プロセスとして起動しておく。APIを先に起動すると、受信処理が `status.json` に `status: ok` を公開する。
受信処理は新しいグループ設定を反映したログインセッション、またはsystemdから起動する。

## 4. カメラ

`KD_edge_cam/esp/camera/transfer_secrets.h.example` を同じフォルダの `transfer_secrets.h` にコピーする。

```c
#define CAMERA_TRANSFER_MODE 2
#define CAMERA_SFTP_PORT 22
#define CAMERA_SFTP_USER "camera-upload"
#define CAMERA_SFTP_HOST_FINGERPRINT "SHA256:Piで確認した指紋"
#define CAMERA_SFTP_KEY_PATH "/ssh/camera_ed25519"
#define CAMERA_SFTP_KEY_PASSPHRASE ""
#define CAMERA_SFTP_REMOTE_ROOT "/transfer"
```

`camera.ino` の `net::WIFI_SSID` / `WIFI_PASS` を現地ネットワークに合わせる。
`net::PI_MDNS_HOST` はPiのホスト名（`.local` を除く、既定 `raspberrypi`）に合わせる。
ESP32コア3.2.0、ArduinoJson 7.0.4、LibSSH-ESP32 5.9.0でSFTP版のコンパイル・リンクを確認済み。
Arduino IDEでの準備と検証条件は [BUILD.md](../KD_edge_cam/BUILD.md) を参照。SFTP通信の実機動作は未検証。

## 5. 確認

- シリアルログの `[SFTP] Connection/auth OK` と `Receipt OK` を確認する。
- `http://<PiのIP>:8000/gallery` で受信画像を確認する。
- 通信断からの復帰後に再送されること、同じサイクルの再送で推論ジョブが重複しないことを確認する。
- 画像保存後にDONEが上がり、PICが電源を切るところまで確認する。

ローカルの受信結合テスト：

```bash
python -m unittest discover -s "system v2.0/KD_pi_server" -p test_camera_sftp.py -v
```

このテストは実際のAPI・保存処理を使用するが、SSH接続、カメラのビルド、推論モデルの実行を対象にしない。
受信領域の未完了ファイルと受領通知には自動削除を実装していないため、運用前に保存期間と容量監視を決める。
