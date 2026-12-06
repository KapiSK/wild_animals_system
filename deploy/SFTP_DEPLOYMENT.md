# カメラ・エッジ・satos・クラウドのSFTP運用

対象は `system v2.0/KD_edge_cam/esp/camera`、`KD_pi_server`、`satos`、`original_server` です。
satosの導入・既存状態の引継ぎは [satos/SFTP.md](../system%20v2.0/satos/SFTP.md) を参照してください。
`esp/camera_s3_plus` は別のHTTP版スケッチです。本手順では運用対象の `esp/camera` を使用します。

## 転送経路と完了条件

```text
ESP32 --SFTP(画像・カメラログ)--> Pi OpenSSH inbox
                                  ↓ 同じPiのHTTP API
                               永続保存・推論・送信待ちSQLite
                                  ↓ SFTP(転送対象画像・稼働通知)
                               Cloud OpenSSH inbox
                                  ↓ 同じCloudのHTTP API
                               永続保存・推論キュー・分類・通知

Gmail --IMAP/TLS--> satos --SFTP(JPEG・元MOV・カメラ状態情報)--> Cloud OpenSSH inbox
```

ノード間の画像転送とエッジ稼働通知がSFTPになります。
受信したデータをアプリへ渡すHTTPは、各サーバー内の `127.0.0.1` で使用します。
Web管理画面もHTTP/HTTPSのままです。SSHにWeb画面の役割を持たせる構成ではありません。
カメラログの保存先は従来どおりPiです。satosは画像に加えて元MOV動画とカメラ状態情報を送信します。
動画は最大256 MiBで、カメラ・イベント番号とハッシュにより重複保存を防ぎます。
状態情報は保存後に受領通知を返し、遅れて届いた再送で新しい値を上書きしません。

各転送はランダムなtokenを使い、`.data.part` → `.data`、`.json.part` → `.ready` の順で公開します。
受信側はサイズとSHA-256を検査し、アプリの保存完了後に `receipts/<token>.json` を公開します。
送信側はstatus・SHA-256・receipt_idの一致を確認します。SSH書き込み完了だけでは送信済みにしません。
画像の同一性はtokenではなく、カメラ・サイクル・画像番号とハッシュで判断します。
同じ画像の再送は推論ジョブを増やさず、同じIDで内容が違う場合は受領しません。
クラウドへの到着は推論・分類・メール通知の完了を意味しません。

## 配置するファイル

リポジトリ直下に以下が必要です。サーバーフォルダだけをコピーしないでください。

```text
test2/
  pipeline_common.py
  transfer_protocol.py
  transfer_receiver.py
  file_transfer.py
  deploy/setup_sftp_inbox.sh
  deploy/migrate_production.py
  system v2.0/KD_pi_server/
  system v2.0/original_server/
  system v2.0/satos/
```

カメラ→Piの鍵・SD設定は [CAMERA_SFTP.md](../system%20v2.0/KD_pi_server/CAMERA_SFTP.md) を参照します。
既存本番のディレクトリ移行は各フォルダの `PRODUCTION_MIGRATION.md` を先に読み、
旧データと復旧用コードを保管してください。コード移動のためにDB内の絶対パスは書き換えません。

## クラウドのSSH受信先

以下は **新規構築例** です。`wildcloud` はクラウドAPIの既存実行ユーザーに置き換えます。
既にユーザー・グループ・受信領域がある場合はその設定を引き継ぎ、重ねて作成しません。

```bash
sudo apt-get install openssh-server
sudo groupadd --system wild-transfer
sudo useradd -M -g wild-transfer -d /transfer -s /usr/sbin/nologin edge-upload
sudo usermod -aG wild-transfer wildcloud
sudo install -d -o root -g root -m 0755 /srv/wild-animals-sftp
sudo install -d -o wildcloud -g wild-transfer -m 2750 /srv/wild-animals-sftp/transfer
sudo install -d -o wildcloud -g wild-transfer -m 2770 /srv/wild-animals-sftp/transfer/incoming
sudo install -d -o wildcloud -g wild-transfer -m 2750 /srv/wild-animals-sftp/transfer/receipts
sudo install -d -o root -g root -m 0755 /etc/ssh/authorized_keys
```

エッジのAPI実行ユーザーで鍵を作ります。秘密鍵をクラウドへコピーしないでください。
無人運転で暗号化鍵を使う場合は `.env` の `SFTP_KEY_PASSPHRASE` も設定します。

```bash
# エッジ上、API実行ユーザーとして実行
install -d -m 0700 ~/.ssh
ssh-keygen -t ed25519 -f ~/.ssh/cloud_ed25519
```

その公開鍵 `cloud_ed25519.pub` をクラウドの
`/etc/ssh/authorized_keys/edge-upload` へ配置します（root所有・0644）。
クラウドの `/etc/ssh/sshd_config.d/wild-animal-edge-upload.conf` の例です。

```text
Match User edge-upload
    ChrootDirectory /srv/wild-animals-sftp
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
# クラウド上。検証成功後に反映
sudo sshd -t
sudo systemctl reload ssh
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
```

最後のコマンドの指紋を、クラウド管理コンソール等の信頼できる経路で確認します。
エッジで取得した公開ホスト鍵の指紋をそれと照合し、一致した鍵だけをknown_hostsに保存します。

```bash
# エッジ上。ホスト名はSFTP_HOSTと同じにする
ssh-keyscan -p 22 -t ed25519 cloud.example.com > /tmp/cloud-host-key.candidate
ssh-keygen -lf /tmp/cloud-host-key.candidate -E sha256
# 指紋がクラウド側と一致したことを確認してから実行
install -m 0600 /tmp/cloud-host-key.candidate ~/.ssh/cloud_known_hosts
```

送信処理は指定されたknown_hostsだけを使用し、未登録・不一致の鍵を拒否します。
SSH agent、他の秘密鍵、パスワード、HTTPへの自動フォールバックは使用しません。
SSHの実装は [Paramiko SSHClient](https://docs.paramiko.org/en/stable/api/client.html) を使用しています。

複数エッジを分離運用する場合は、アップロード用アカウント・chroot・`.env.transfer`・
importerサービスを各エッジに割り当てます。`setup_sftp_inbox.sh --service 名前 --env-file 絶対パス`
で個別に登録できます。同じinboxへのimporter二重起動はロックで拒否します。

## クラウドAPIとimporter

例ではチェックアウト先を `/opt/wild_animals` とします。
まずクラウドのコードとAPIを更新し、モデルを用意して `/healthz` が正常なことを確認します。
新規構築の `setup_cloud_services.sh` は現在のチェックアウトのAPIだけを構築し、
`.env.transfer` がある場合はimporterも登録します。既存本番の移行には `migrate_production.sh` を使います。

```bash
REPO='/opt/wild_animals'
CLOUD="$REPO/system v2.0/original_server"
cp -n "$CLOUD/.env.transfer.example" "$CLOUD/.env.transfer"
chmod 600 "$CLOUD/.env.transfer"
# 編集: API_TOKENはクラウドAPIの既存.envと一致させる
nano "$CLOUD/.env.transfer"
curl --fail http://127.0.0.1:8000/healthz
sudo bash "$CLOUD/setup_sftp_inbox.sh"
```

設定内容の例です。トークンは例示値のまま使用しないでください。

```dotenv
API_TOKEN=クラウドAPIの実際のトークン
TRANSFER_ROOT=/srv/wild-animals-sftp/transfer
INGEST_API_URL=http://127.0.0.1:8000
MIN_FREE_MB=64
```

`TRANSFER_ROOT` はクラウドOS上の絶対パス、エッジの `SFTP_REMOTE_ROOT=/transfer` はchroot内のパスです。
importerの実行ユーザーが `.env.transfer` を読めること、受信ディレクトリへ書けることが必要です。
`setup_sftp_inbox.sh` はSSH設定を変更せず、既存APIのUser/Groupでimporterだけを登録します。

前の移行スクリプトで `venv-handover` と旧 `.env` を使う構成に切り替えた場合は、次のように指定します。

```bash
sudo bash "$CLOUD/setup_sftp_inbox.sh" \
  --venv "$CLOUD/venv-handover" \
  --env-file "$REPO/original_server/.env.transfer"
```

既存importerを `migrate_production.sh` で移行済みなら再登録は不要です。
専用drop-inがあるサービスの再登録は拒否するため、構成変更は既存drop-inと運用手順を確認してください。

## エッジのクラウド送信設定

`KD_pi_server/.env.sftp.example` の項目を、**実際にAPIが読んでいる `.env`** へ統合します。
`API_TOKEN` や既存のモデル・保存先設定を上書きしないでください。
移行済み環境では旧 `KD_pi_server/.env` が使用されます。

```dotenv
CLOUD_TRANSFER_MODE=sftp
LOCAL_MODE=False
SFTP_HOST=cloud.example.com
SFTP_PORT=22
SFTP_USER=edge-upload
SFTP_KEY_FILE=/home/wildcam/.ssh/cloud_ed25519
SFTP_KNOWN_HOSTS=/home/wildcam/.ssh/cloud_known_hosts
SFTP_REMOTE_ROOT=/transfer
SFTP_TIMEOUT=30
SFTP_RECEIPT_TIMEOUT=120
SFTP_KEY_PASSPHRASE=
NODE_ID=edge-01
```

`NODE_ID` はエッジごとに別名を設定します。稼働通知は通常1時間ごと、失敗時は1分後に最新状態を再送します。
画像は既存SQLiteの送信ジョブが再送を管理します。SFTP受領を確認するまでは転送済みにしません。
`SFTP_TIMEOUT` は接続・I/Oのタイムアウト、`SFTP_RECEIPT_TIMEOUT` はアップロード開始から
アプリ受領確認までの待ち時間です。回線速度に合わせて設定してください。
サーバー間の時計を同期してください。古い `status.json`（60秒超）や異なる受信roleへは送信しません。

Piのvenvには `paramiko>=3.5,<5` が必要で、既存 `requirements.txt` に含まれています。
準備済みvenvで `python -c "import paramiko"` を確認します。
クラウド送信に `MAIN_SERVER_URL` は使いません。既存の値を残してもSFTPモードではHTTPへ送信しません。
カメラ→Piの `.env.transfer` のAPI_TOKENはPi APIと、クラウドの `.env.transfer` はクラウドAPIと一致させます。
トークンをSFTPマニフェストに含める必要はありません。

```bash
sudo systemctl restart wild-animal-edge-main.service
sudo journalctl -u wild-animal-edge-main.service -n 100 --no-pager
```

## 受入・障害時の確認

1. クラウド、次にPiの順でAPIとimporterを起動し、`/healthz` と各inboxの `status.json` を確認します。
2. カメラから画像を送信し、Piの受領・推論・送信待ちジョブ、クラウドの画像・推論ジョブを確認します。
   クラウドへの転送対象は既存の推論判定に従います。非検出画像は通常クラウドへ転送されません。
3. クラウド停止・回線切断中は送信済みにならず、復旧後に再送されることを確認します。
4. 同一サイクルの再送で画像・推論ジョブが重複しないことと、クラウドの稼働情報にNODE_IDが出ることを確認します。
5. 推論・分類・通知まで確認し、最後に再起動後の自動起動を確認します。

受信失敗した `.ready`/`.data` は成功通知を出さず残します。
`.part`、未処理ファイル、受領通知の自動削除はありません。容量・inodeと保存期間を運用で管理し、
再送中のファイルや未受領データを一括削除しないでください。
`LOCAL_MODE=True` は送信を保留します。HTTPへ戻す場合は `CLOUD_TRANSFER_MODE=http` と
既存のMAIN_SERVER_URL/API_TOKENを確認してAPIを再起動します。データとSQLiteは共通なので削除しません。

## ローカル検証

リポジトリ直下から、FastAPI/httpx/python-dotenv/OpenCV/Paramikoが入った検証環境で実行します。

```bash
python -m unittest discover -s deploy -p 'test_sftp*.py' -v
python -m unittest discover -s 'system v2.0/KD_pi_server' -p test_camera_sftp.py -v
python -m unittest discover -s deploy -p test_migrate_production.py -v
```

SFTPテストでは一時鍵と127.0.0.1上のSSHサーバーを使い、実転送・ホスト鍵・公開鍵認証も検査します。
クラウドの実際の受信ハンドラー・SQLiteを使用しますが、モデル起動とESP32実機通信は対象外です。
本番のOpenSSHアカウント・権限・モデル・回線を含む上記の受入確認は別途必要です。
