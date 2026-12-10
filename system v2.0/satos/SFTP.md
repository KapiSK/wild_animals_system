# satos → クラウドのSFTP導入

転送対象は、検出対象を含むイベントの抽出JPEG（最大3枚）、元MOV動画（最大256 MiB）、
メール本文から取得したカメラ状態情報です。Gmailの取得は引き続きIMAP/TLSを使用します。
`ENABLE_LOCAL_YOLO=false` の場合は従来どおり全イベントを転送します。

## 1. クラウドを先に更新

satosの旧コード・保存データは、Git更新前に[旧アプリ退避手順](../../deploy/OLD_APP_BACKUP.md)の `satos` で保管できます。

[共通導入手順](../../deploy/SFTP_DEPLOYMENT.md) に従い、クラウドAPIとimporterを更新します。
`status.json` の `kinds` に `image`、`video`、`telemetry` があることを確認してください。
新しい `original_server/video_receipts.py` も配置します。

satos専用のSSH公開鍵と `satos-upload` アカウントを用意し、信頼できる経路で確認した
クラウドのホスト鍵をsatosのknown_hostsへ登録します。
受信領域をエッジと分離する場合は、アカウントごとにchroot・`.env.transfer` とimporterを作成します。
例：クラウドで `setup_sftp_inbox.sh --service wild-animal-satos-sftp-inbox --env-file /absolute/satos.env.transfer`。
クラウドAPIとそのSQLiteは共通で使用できます。

## 2. satosの設定とサービス

リポジトリ直下の `pipeline_common.py`、`transfer_protocol.py`、`file_transfer.py` と、
`system v2.0/satos` 一式を配置します。
現在サービスが使用する `.env` に [.env.sftp.example](.env.sftp.example) の項目を統合します。
Gmail認証・保存先・`STATE_FILE`・YOLO設定を維持してください。
`CLOUD_TRANSFER_MODE` の既定値は互換性のため `http` です。SFTP使用時は明示的に `sftp` を指定します。
SFTPでは `CLOUD_SERVER_URL` は不要で、値が残っていてもHTTP送信しません。

```bash
REPO='/home/operator/prod_env/test2'
SATOS="$REPO/system v2.0/satos"
# 既存のサービスと実際の保存先・実行ユーザーを確認する
sudo systemctl show satos-integration-main -p User -p WorkingDirectory
# 既存.envを編集し、鍵の所有者・読み取り権限を確認後に実行
sudo bash "$SATOS/setup_satos_services.sh"
sudo systemctl status satos-integration-main
sudo journalctl -u satos-integration-main -n 100 --no-pager
```

セットアップは現在のチェックアウトだけを登録します。既存サービスのWorkingDirectoryを引き継ぐので、
旧 `satos` にある動画・フレーム・メール処理状態と `.env` を削除しないでください。
新規venvは `system v2.0/satos/venv-sftp` に作成します。移動した旧venvは再利用しません。
実行環境には `python3-venv` とffmpeg（または既存の `FFMPEG_PATH`）が必要です。
別名のサービスや未登録の旧配置は、次のように明示します。

```bash
sudo env SERVICE_NAME=satos-integration-main STATE_DIR="$REPO/satos" RUN_USER=operator \
  bash "$SATOS/setup_satos_services.sh"
```

`.env` を直接読み込むため、既存unitの独自Environment設定・追加引数は事前に確認してください。
drop-inが存在する場合は再登録を拒否します。既存unitは `.before-sftp-日時` に退避します。
保守時間に既存workerの処理完了を確認して切り替えてください。

## 3. 再送と受入確認

メール添付をディスクに保存し、SQLiteへ処理ジョブを確定してから既読にします。
既読はクラウド受領完了ではなく、satosが再送責任を引き受けたことを意味します。
推論判定・送信対象フレーム・イベント番号を保存し、転送失敗後も同じ内容で再送します。
再起動で残った処理中ジョブはリース期限（通常最大120秒）後に再開します。
全ファイルの受領確認後に完了とし、送信元の動画・フレームは自動削除しません。

イベント番号はメールアカウント・フォルダ・UIDVALIDITY・UID・添付番号から生成する数値です。
従来の単独UID番号とは異なり、別メールボックスや複数添付の衝突を防ぎます。
既定の保存名 `日付_UID_添付番号_KD1X000121.mov` からカメラID `KD1` を取得します。
独自の `FILE_NAME_TEMPLATE` を使う場合は、実ファイル名とクラウド上のカメラIDを受入時に確認してください。

1. 検出対象を含むテストメールを送り、カメラID、JPEG、元MOV、状態情報をクラウドで確認します。
2. クラウド停止中も動画・フレームと未完了ジョブが残ることを確認します。
3. satosを再起動してクラウドを復旧し、同一イベントに動画・推論ジョブが増殖しないことを確認します。
4. 通知・分類を含む通常処理と、自動起動を確認します。

`sftp_outbox.sqlite3` とWAL/SHM、元動画・フレームを保管してください。
停止中の整合したバックアップを取得し、未送信データを削除しないでください。
既存HTTP版が過去に失敗したデータは新キューへ自動登録しません。必要な過去メールは個別に再処理します。
SFTPからHTTPへ戻しても保留中のSFTPジョブはHTTPで送信されません。SFTP復帰後に再開します。
