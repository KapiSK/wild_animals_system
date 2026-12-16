# カメラ・エッジ・satos・クラウドのSFTP運用

本番カメラ→エッジには [カメラFTP運用手順](../system%20v2.0/KD_pi_server/CAMERA_FTP.md) を使います。以下のカメラ向けOpenSSH設定はSFTPを選択した場合に適用します。エッジ→クラウドとsatos→クラウドは引き続き本資料のSFTP設定を使います。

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

旧配置で稼働中の本番機は、Git更新前に[クラウド移行手順](../system%20v2.0/original_server/PRODUCTION_MIGRATION.md)・[エッジ移行手順](../system%20v2.0/KD_pi_server/PRODUCTION_MIGRATION.md)に従い、旧コード・venv・設定・データを復旧できる状態にします。SQLiteは書き込みを停止した状態のスナップショットなどで整合性を確保します。更新後は各ノードの `migrate_production.sh --check` で既存サービスの引継ぎ内容を確認します。

リポジトリ直下に以下が必要です。サーバーフォルダだけをコピーしないでください。

```text
test2/
  pipeline_common.py
  node_health.py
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

### sparse-checkoutで共有ファイルが不足した場合

ノード別にsparse-checkoutしている場合、`git pull` が `Already up to date` でも共有ファイルが作業ツリーにない場合があります。クラウド・エッジそれぞれのチェックアウト内で次を確認します。

```bash
REPO=$(git rev-parse --show-toplevel)
cd "$REPO"
ls -l deploy/setup_sftp_inbox.sh deploy/migrate_production.py \
  transfer_receiver.py transfer_protocol.py pipeline_common.py file_transfer.py node_health.py
```

不足時は `git sparse-checkout list` と `git status --short` を確認します。cone方式では `git sparse-checkout add deploy`（ルートのファイルは対象）、パターン方式では下記のように既存の取得対象に追加します。各機器の `system v2.0` 配下の担当フォルダも取得対象に含めます。ローカル変更があるファイルは差分を確認してから更新します。

```bash
# パターン方式のみ。リポジトリ直下で実行
git sparse-checkout add '/deploy/' '/transfer_receiver.py' '/transfer_protocol.py' \
  '/pipeline_common.py' '/file_transfer.py' '/node_health.py'
```

カメラの生存監視、集約待ち時間、管理者画面の設定は [稼働監視の導入と確認](MONITORING.md) を参照してください。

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
read -r -p '接続先クラウドの実ホスト名またはIP: ' cloud_host
candidate=$(mktemp)
ssh-keyscan -p 22 -t ed25519 "$cloud_host" > "$candidate" && ssh-keygen -lf "$candidate" -E sha256
# 指紋がクラウド側と一致したことを確認してから実行
test -s "$candidate" && install -m 0600 "$candidate" ~/.ssh/cloud_known_hosts
```

送信処理は指定されたknown_hostsだけを使用し、未登録・不一致の鍵を拒否します。
SSH agent、他の秘密鍵、パスワード、HTTPへの自動フォールバックは使用しません。
SSHの実装は [Paramiko SSHClient](https://docs.paramiko.org/en/stable/api/client.html) を使用しています。

複数エッジを分離運用する場合は、アップロード用アカウント・chroot・`.env.transfer`・
importerサービスを各エッジに割り当てます。`setup_sftp_inbox.sh --service 名前 --env-file 絶対パス`
で個別に登録できます。同じinboxへのimporter二重起動はロックで拒否します。

## クラウドAPIとimporter

まず対象機器で `systemctl list-unit-files 'wild-animal*'` を確認し、実際のAPI名を使って `systemctl show サービス名 -p User -p WorkingDirectory -p ExecStart --no-pager` を実行します。テストクラウドではAPIが `wild-animal-server-local`、Pythonは新配置の `venv/bin/python` でした。旧配置からの移行では旧保存先の設定を引き継ぐため、実機ごとに確認します。

受信設定のひな形はクラウドが `.env.transfer.example`、エッジが `.env.sftp-inbox.example` です。各機器で `.env.transfer` をUTF-8で保存し、その機器のAPIと同じ `API_TOKEN` を設定します。`UnicodeDecodeError` が出た場合は元ファイルを保管し、文字コードを確認してUTF-8で保存し直します。

例ではチェックアウト先を `/opt/wild_animals` とします。
まずクラウドのコードとAPIを更新し、モデルを用意して `/healthz` が正常なことを確認します。
新規構築の `setup_cloud_services.sh` は現在のチェックアウトのAPIだけを構築し、
`.env.transfer` がある場合はimporterも登録します。既存本番の移行には `migrate_production.sh` を使います。

```bash
REPO=$(git rev-parse --show-toplevel)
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

テスト環境の対象はテストクラウドとテストエッジです。本番はクラウド → エッジ → カメラ1台の順に切り替え、以下の受領・再送を確認してから残りのカメラへ展開します。satosは本番クラウドの `status.json` の `kinds` に `image`・`video`・`telemetry` が揃ってから追加します。既存のGmail設定・処理状態・保存先を保全し、サービスを再起動する `setup_satos_services.sh` は保守時間に実行します。対象メール1件でJPEG・元動画・状態情報の受領まで確認してください。

**設定時のエラーと確認先**

| 表示・症状 | 対象機器で確認すること |
| --- | --- |
| `../../deploy/setup_sftp_inbox.sh: No such file`、`Missing file: .../transfer_receiver.py` | 上記のsparse-checkoutと共有ファイルを確認 |
| `Set up the local API service first` | 稼働中のAPI名を `--api-service` に指定。テストクラウドでは `--api-service wild-animal-server-local --service wild-animal-cloud-sftp-inbox-local` を使用 |
| 指定したPythonや設定ファイルが見つからない | 実在するvenvディレクトリを `--venv`、UTF-8の受信設定の絶対パスを `--env-file` に指定。空白を含むパスは引用符で囲む |
| `/healthz` は正常だが受信unitや `status.json` がない | 同じ機器で `TRANSFER_ROOT` 配下の `incoming`・`receipts` とAPI実行ユーザーの権限を確認し、未登録ならその機器の `setup_sftp_inbox.sh` を実行。登録時の `--service` 名でログを確認 |
| カメラが `SSH public-key authentication failed` | エッジ上で `camera-upload` に適用される公開鍵の参照先を確認。[カメラ受信のSSH設定と指紋の照合](../system%20v2.0/KD_pi_server/CAMERA_SFTP.md) |

1. クラウド、次にPiの順でAPIとimporterを起動し、`/healthz` と各inboxの `status.json` を確認します。
2. カメラから画像を送信し、Piの受領・推論・送信待ちジョブ、クラウドの画像・推論ジョブを確認します。
   クラウドへの転送対象は既存の推論判定に従います。非検出画像は通常クラウドへ転送されません。
3. クラウド停止・回線切断中は送信済みにならず、復旧後に再送されることを確認します。
4. 同一サイクルの再送で画像・推論ジョブが重複しないことと、クラウドの稼働情報にNODE_IDが出ることを確認します。
5. 推論・分類・通知まで確認し、最後に再起動後の自動起動を確認します。

受信失敗した `.ready` と `.data` は成功通知を出さず保全します。
一時的なAPI障害、認証エラー、容量不足では、転送ごとに5秒から最長300秒まで再試行間隔を延ばします。
別の転送は待たずに処理します。サービス再起動時に待ち時間はリセットされます。

### エッジでの受信衝突と不完全ファイル

自作カメラのFTPとSFTPが使用するエッジの受信サービスには、次の隔離処理があります。
クラウドと、既製品カメラが直接APIに送る経路には適用されません。

| 保存場所（`TRANSFER_ROOT` 配下） | 条件 |
|---|---|
| `.quarantine/conflict-*/` | ローカルAPIがHTTP 409を返した。既存の画像IDと受信した画像の内容が衝突した場合など |
| `.quarantine/invalid-*/` | 空または不正なマニフェスト、データ欠落、サイズ・ハッシュ不一致などを初めて検出してから、ファイルが60秒以上変わらず、再試行しても不正だった場合 |

隔離先は転送ごとに作成し、元のファイル名を保持します。自動削除や再投入はしません。
公開前の `.part` や、対応する `.ready` がない `.data` は処理対象外です。
隔離した転送には受領通知が発行されないため、カメラが再送すると別の隔離記録が増える場合があります。

テストエッジでの確認例です。本番では実際の `TRANSFER_ROOT` と受信サービス名に合わせます。

```bash
ROOT=/srv/wild-animals-camera-sftp/transfer
find "$ROOT/incoming" -maxdepth 1 -name '*.ready' -type f | wc -l
if [ -d "$ROOT/.quarantine" ]; then
  du -sh "$ROOT/.quarantine"
  find "$ROOT/.quarantine" -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | cut -d- -f1 | sort | uniq -c
fi
journalctl -u wild-animal-edge-sftp-inbox --since '10 minutes ago' --no-pager |
  grep -E 'Transfer quarantined|Cannot quarantine|Transfer retained'
```

衝突時はカメラのMAC、連番、画像番号、SHA-256を保存済み画像と照合します。
SD交換後は連番ファイルを確認してください。既存画像を上書きしたり、衝突を解消せず同じ転送を再投入したりしないでください。
隔離途中に電源断があった場合は同じトークンのファイルを `incoming` と隔離先の両方で確認します。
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
