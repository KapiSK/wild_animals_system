# カメラから本番エッジへのFTP送信

| カメラ | FTPユーザー | 撮影元と画像の識別 |
|---|---|---|
| 自作ESP32（`esp/camera`） | 全台共通の `camera` | ファームウェアのファイル名・マニフェストにあるカメラID、サイクル、画像番号 |
| 既製品 | 1台ごとに `ltl01`、`ltl02` など | 撮影元はログインユーザーで識別。3秒動画1本から同じサイクルのJPEGを3枚抽出 |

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

カメラを動画撮影、長さ3秒に設定し、FTPの送信対象に元動画を指定します。受信側はバイナリの `STOR` でAVI・MOV・MP4（1本64 MiBまで）を受け付けます。機種によっては動画モードでもFTPにはプレビューJPEGのみを送るため、初回はログで実際の拡張子を確認します。

エッジではOpenCVのFFmpegバックエンドで0・1・2秒地点のフレームをJPEG化し、画像番号1・2・3として既存の推論処理に渡します。FTPユーザーと動画内容から同じサイクルIDを再現できるので、元の命名規則の設定は不要です。3枚のAPI受領を照合すると元動画の一時ファイルを削除してFTP成功（226）を返します。動画はクラウドに保存しません。短すぎる動画・未対応コーデック・APIエラーではFTP失敗（451）を返し、一時ファイルを破棄します。カメラから同じ動画を再送すると、既に受領した画像は重複登録されません。エッジ側の処理はカメラのSD原本を削除しません。

動画のサイクル番号はエッジで初めて動画を正常に読み取れた転送の受信時刻（日本時間、年月日時分秒＋マイクロ秒）です。例：`ftp_ltl01-20261211134633123456-1.jpg`。FTPサービスはユーザー・動画ハッシュと番号の対応を、受信設定ファイルと同じディレクトリの `camera_ftp_video_cycles.sqlite3` に保存します。サービスユーザーにこのディレクトリの書き込み権限を付け、移行時にはDBも引き継いでください。旧ハッシュ番号の画像はそのまま参照できます。切り替え前の動画を再送すると、初回は新しい時刻番号で登録されます。

## Piの設定

既存APIの `curl --fail http://127.0.0.1:8000/healthz` が成功することを確認します。次のコマンドはPiの `system v2.0/KD_pi_server` で、APIの実行ユーザーとして実行します。移行済みのPiでは `venv/bin/python` を実際のPythonに読み替えます。

```bash
venv/bin/python -c 'import cv2, pyftpdlib, dotenv, httpx; from PIL import Image; assert cv2.videoio_registry.hasBackend(cv2.CAP_FFMPEG), "OpenCV FFmpeg backend required"'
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

## JPEGを直接送る機種の連写設定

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

既製品はまず1台で1回撮影し、FTPログの `STOR ...AVI`（またはMOV・MP4）が `completed=1` となり、`http://<PiのIP>:8000/gallery` に同じ `ftp_ltl01-...` サイクルの画像が3枚表示されることを確認します。JPEGだけが届く場合は従来の静止画受信になります。自作機はシリアルログの `[FTP] Receipt OK` が保存完了の目印です。アカウントやファイル名パターンを変更した後はFTPサービスを再起動します。
## 既製品カメラのMACアドレスを確認する

カメラで1回FTP転送し、エッジで次を実行します。専用FTPユーザ（例 `ltl01`）のログイン成功行の先頭付近にある接続元IPv4アドレスを確認します。

```bash
sudo journalctl --since '10 minutes ago' --no-pager | grep -F 'USER ' | grep -F "'ltl01' logged in"
```

カメラが同じLANにいて、接続元IPが例えば `192.168.50.9` なら、転送直後に次を実行します。

```bash
ip -4 neigh show to 192.168.50.9 dev eth0
```

`lladdr` の直後がMACアドレスです。表示されない場合は、カメラが起きている間に再度転送します。ルーターやNATを経由する構成では、カメラ側APの接続端末一覧でIPとMACを照合します。アプリで使うカメラIDは専用FTPユーザに対応する `ftp_ltl01` です。
