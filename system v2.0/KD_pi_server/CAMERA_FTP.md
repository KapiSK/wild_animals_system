# カメラから本番エッジへのFTP送信

| カメラ | FTPユーザー | 撮影元と画像の識別 |
|---|---|---|
| 自作ESP32（`esp/camera`） | 全台共通の `camera` | ファームウェアのファイル名・マニフェストにあるカメラID、サイクル、画像番号 |
| 既製品 | 1台ごとに `ltl01`、`ltl02` など | ログインユーザーで撮影元を特定。元のファイル名は機種ごとの形式で受信 |

両方とも同じPiのFTPポートに接続します。エッジ→クラウドの送信設定は `CLOUD_TRANSFER_MODE=sftp` です。

## 自作機の受信準備

自作機はFTPで `status.json` を取得し、画像・ログとマニフェストを `incoming` に保存します。エッジの受信プロセス（importer）がローカルAPIに渡し、カメラは `receipts` のIDとハッシュを照合して送信完了にします。

すでにエッジ用importerが稼働していれば、その `.env.transfer` の `TRANSFER_ROOT` と下記の `FTP_SHARED_ROOT` を一致させ、FTPサービスを同じOSユーザーで起動してください。新設する場合の例は次のとおりです。更新済みの `system v2.0/KD_pi_server` で実行し、移行時に使ったPython環境を指定します。

```bash
EDGE="$PWD"
OLD=/home/slab/project/wild_animals_system/KD_pi_server
ROOT=/srv/wild-animals-camera-ftp/transfer
sudo install -d -o slab -g "$(id -gn slab)" -m 0700 "$ROOT" "$ROOT/incoming" "$ROOT/receipts"
umask 077
test -f "$OLD/.env.camera-inbox" || cp "$EDGE/.env.sftp-inbox.example" "$OLD/.env.camera-inbox"
nano "$OLD/.env.camera-inbox"
# TRANSFER_ROOT=/srv/wild-animals-camera-ftp/transfer、API_TOKENはkd-edgeと同じ値
sudo bash "$EDGE/setup_sftp_inbox.sh" --api-service kd-edge --service wild-animal-camera-inbox \
  --venv "$EDGE/venv-handover" --env-file "$OLD/.env.camera-inbox"
cat "$ROOT/status.json"
```

このセットアップはファイルを監視するimporterを登録します。カメラのログインは下記のFTPサービスが担当します。同じ受信ディレクトリにはimporterを1つだけ起動してください。

自作機の `esp/camera/transfer_secrets.h` はひな形から用意し、既存ファイルがある場合はその中の `CAMERA_TRANSFER_MODE` も `1` に変更します。`CAMERA_FTP_USER` を `"camera"`、`CAMERA_FTP_PASSWORD` を共通ユーザーのパスワード、`CAMERA_FTP_PORT` をPiと同じ値に設定し、PiのIPを確認して書き込みます。

## 既製品の設定

対象機種は **LTL-6210 ULTRA 4G** です。1台目に `ltl01`、2台目に `ltl02` のように専用のFTPユーザー名を割り当て、Piは認証済みのユーザー名をカメラIDとして使います。画像へのIDの書き込みや、カメラ側の Serial No. の設定は不要です。複数台から同名の画像が届いても、ギャラリーでは保存名の先頭（`ftp_ltl01-`、`ftp_ltl02-`）で撮影元を確認できます。

カメラの静止画撮影枚数は1回につき3枚に設定します。受信対象はバイナリモードで直接 `STOR` されるJPEG（拡張子 `.jpg` または `.jpeg`、各16 MiBまで）です。初回は各カメラを1回ずつ作動させ、SDカードの撮影枚数とギャラリーの受信枚数を照合してください。この機種が1回の撮影で3枚すべてをFTP送信するかは実機で確認が必要です。

## Piの設定

既存APIの `curl --fail http://127.0.0.1:8000/healthz` が成功することを確認します。次のコマンドはPiの `system v2.0/KD_pi_server` で、APIの実行ユーザーとして実行します。移行済みのPiでは `venv/bin/python` を実際のPythonに読み替えます。

```bash
venv/bin/python -c 'import pyftpdlib, dotenv, httpx'
umask 077
touch .env.camera-ftp
chmod 600 .env.camera-ftp
```

`.env.camera-ftp` に次を設定します。IPはカメラから到達できるPiのLANアドレス、APIトークンは稼働中のエッジAPIと同じ値にします。自作機には共通パスワード、既製品には台ごとに異なるパスワードを設定します。

```dotenv
FTP_HOST=192.168.1.20
FTP_PORT=2121
FTP_PASSIVE_MIN=50000
FTP_PASSIVE_MAX=50031
FTP_ACCOUNTS='{"camera":"自作機共通のパスワード","ltl01":"1台目のパスワード","ltl02":"2台目のパスワード"}'
FTP_SHARED_USER=camera
FTP_SHARED_ROOT=/srv/wild-animals-camera-ftp/transfer
API_TOKEN=エッジAPIのトークン
```

通常FTPは認証情報と画像を平文で送るため、カメラ用LAN内で使います。カメラ側は接続先を上記IP、ポートを2121、パッシブモード、送信先ディレクトリを `/` に設定します。ファイアウォールを使用する場合はカメラからPiへのTCP 2121と50000–50031を許可してください。ポート21固定の機種では `FTP_PORT=21` に変更し、下記サービスの `[Service]` に `AmbientCapabilities=CAP_NET_BIND_SERVICE` を追加します。

## 3枚を同じ撮影として扱う設定

LTL-6210 ULTRA 4GのFTPファイル名は実機未確認のため、導入時はパターンを未設定にします。カメラの識別にはFTPユーザー名だけで足ります。`FTP_BURST_PATTERNS` でユーザーごとに指定できます。旧設定の `FTP_BURST_PATTERN` がある場合は個別指定のない既製品に適用されます。

ファイル名の仕様が不明な段階では、各JPEGを独立した撮影として受け付けます。この場合も全画像がギャラリーと推論キューに入り、撮影の集計には既存のタイムアウト（既定300秒）が適用されます。同じアカウント・パス・内容の再送は重複登録されません。

例えば、1回の撮影で `/20261209_153000_1.jpg`、`/20261209_153000_2.jpg`、`/20261209_153000_3.jpg` が届く機種は、次の1行を追加します。

```dotenv
FTP_BURST_PATTERNS='{"ltl01":"/(?P<cycle>[0-9]{8}_[0-9]{6})_(?P<index>[123])[.]jpg"}'
```

パターンは先頭の `/` を含むFTPパス全体に一致させます。`cycle` は同じ3枚で共通かつ撮影ごとに一意の値、`index` は1・2・3のいずれかです。日付フォルダをまたいで連番が戻る場合は日付も `cycle` に含めます。設定すると順不同でも3枚が同じ撮影にまとまり、不一致のパスはFTPエラーになります。固定ファイル名を毎回上書きする機種では、この設定を省略してください。

## 起動と確認

ポート2121での手動確認は次のコマンドで行います。

```bash
venv/bin/python camera_ftp.py --env-file .env.camera-ftp
```

常時運用では手動プロセスを終了してから、以下を `/etc/systemd/system/wild-animal-vendor-camera-ftp.service` に保存します。`User`、配置先、Pythonのパスは実機の値に置き換えます。

```ini
[Unit]
Description=Edge camera FTP receiver
Wants=network-online.target
After=network-online.target kd-edge.service

[Service]
User=slab
WorkingDirectory=/opt/wild_animals/system v2.0/KD_pi_server
ExecStart="/opt/wild_animals/system v2.0/KD_pi_server/venv/bin/python" camera_ftp.py --env-file .env.camera-ftp
Restart=on-failure
RestartSec=5
PrivateTmp=true
UMask=0077

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now wild-animal-vendor-camera-ftp
sudo journalctl -u wild-animal-vendor-camera-ftp -f
```

既製品2台で同時に撮影し、`http://<PiのIP>:8000/gallery` に各アカウント名を含む画像が3枚ずつ表示されることを確認します。既製品のJPEGへの応答 `226` はエッジAPIへの保存完了を示します。自作機はシリアルログの `[FTP] Receipt OK` が保存完了の目印です。転送途中でJPEGが切れた場合やAPIが停止している場合、カメラ側で再送が必要です。アカウントやファイル名パターンを変更した後はFTPサービスを再起動します。
