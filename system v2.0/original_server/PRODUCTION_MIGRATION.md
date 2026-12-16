# クラウド本番サーバーのディレクトリ移行

対象は `test2/original_server` → `test2/system v2.0/original_server` です。
実際のフォルダ名は **`system v2.0`** です。`test2` 部分は本番のチェックアウト名
（例: `wild_animals_system`）に読み替えてください。Linux/systemd 用です。

## 移行するもの・維持するもの

`migrate_production.sh` は本番の既存 `wild-animal-server-main.service` を引き継ぎます。
コードと専用の新規仮想環境 `venv-handover` を新ディレクトリへ切り替えます。
既存 unit に専用 drop-in を追加するため、サービス名、User/Group、自動起動の設定、
再起動ポリシーは維持します。テストサービスには触れません。

**データは旧ディレクトリに残します。旧フォルダを削除しないでください。**
WorkingDirectory と `WILD_ANIMAL_STATE_DIR` を旧ディレクトリに固定し、次を引き続き使用します。

| 引き継ぐもの | 保存先・注意点 |
| --- | --- |
| `.env`、API_TOKEN、管理者認証、SMTP、PORT、SpeciesNet設定 | 旧 `.env`。新ディレクトリの `.env` は使用しません。管理画面からの保存先も旧 `.env` です |
| 元画像、処理画像、動画、観測JSON | 既存 `received_images`、`processed_images`、`received_videos`、`event_metadata` または既存設定の保存先 |
| SQLiteと処理待ちジョブ | 既存 `PIPELINE_DB`。WAL/SHMも同じ場所で使用します |
| 分類結果・一括分類の進捗 | 既存メタデータと同じ親にある `speciesnet_results`、`species_backfill.json` |
| カメラ・ユーザー・通知設定 | `mac_mapping.json`、`user_access_config.json`、`mailing_lists.json`、`camera_alert_config.json`、`telemetry.json`、`server_sequence.json`、`.disable_notifications` |
| モデル・ログ | 旧作業ディレクトリの `md_v5a.0.0.pt`、`server.log` 等。カスタム絶対パスも維持 |

DB・分類ジョブには画像の絶対パスが入るため、コード移動とデータ移動を同時に行いません。
パスの一括置換、SQLite内の書換え、既存データへの上書きコピーは行いません。
データを新フォルダへ集約したい場合は、別途停止を伴うデータ移行が必要です。

## 1. 本番を更新する前の準備

Git更新前の旧ファイル退避には[旧アプリ退避手順](../../deploy/OLD_APP_BACKUP.md)の `cloud` を使用できます。

1. 保守時間を設け、エッジ・統合サーバーからの送信と、管理画面の設定変更・一括分類を一時停止します。
   停止中の未送信データが送信元に保持されることを確認してください。
2. `sudo systemctl cat wild-animal-server-main.service` で実際の User、WorkingDirectory、ExecStart、
   PORT、追加の引数、drop-in を確認します。unit に秘密情報がある場合、出力を公開しないでください。
3. **Git更新前に**、旧アプリ・旧venv・モデル・共有モジュール
   （リポジトリ直下の `pipeline_common.py`、`transfer_receiver.py`、`node_health.py` 等）を復旧用に保管します。
   Gitで管理されない `.env`、秘密鍵、画像、DB、カメラ設定も対象です。
   外部保存先も含めて、書き込み元を停止した状態のディスクスナップショットまたは整合したバックアップを取得します。
   稼働中のSQLiteファイル単体のコピーをバックアップとしないでください。
4. 新コード、`deploy/migrate_production.py`、ルートの共有モジュールを配置します。
   Gitによる移動では旧コードが消えるため、旧サービスを再起動できるよう旧コードを復旧用コピーから残してください。
   実行中プロセスが残っていても、旧 `server.py` や旧Pythonがない状態ではロールバックできません。
5. 空き容量・inodeを確認します。旧venvを残したまま、新venvとパッケージの一時領域が必要です。
   `python3`、`python3-venv`、`runuser`、systemdが必要です。OSパッケージはこのスクリプトでは変更しません。

保存先は以降の例では `/home/operator/prod_env/test2` とします。
自分の実際の絶対パスに変更してください。各コマンドで同じ `--old-dir` を使用します。

```bash
REPO='/home/operator/prod_env/test2'
SCRIPT="$REPO/system v2.0/original_server/migrate_production.sh"
OLD="$REPO/original_server"

# 読み取りのみ。オプション省略時も --check と同じ
sudo bash "$SCRIPT" --check --old-dir "$OLD"

# 本番を止めずに専用venvを構築。既存venvのコピー・移動はしない
sudo bash "$SCRIPT" --prepare --old-dir "$OLD"

# 保守時間に切替。依存・モデル確認後、設定を退避して停止・切替・起動確認
sudo bash "$SCRIPT" --apply --old-dir "$OLD"
```

チェックは導入計画の表示と基本構成の検査です。全データの検査・モデル推論はしません。
依存関係は新コードの `requirements.txt` に従います。未固定パッケージがあるため、
本番と同じOS/CPUの検証環境で先に確認してください。
必要なら旧環境の `python -m pip freeze` を確認して制約ファイルを用意し、
`--prepare --constraints /absolute/path/constraints.txt` を使用できます。
競合は旧サービスを止める前にエラーになります。インストール失敗で残ったvenvは自動削除せず、
再試行時は `--venv "$REPO/system v2.0/original_server/venv-handover-retry"` のように新しい場所を指定します。
その後の `--apply` にも同じ `--venv` が必要です。

## 2. 自動処理の範囲

- 既存ユーザーの権限でvenv・依存関係・モデルの読み取りを検査します。
- `/var/backups/wild-animals-handover/cloud-日時-PID/` に、既存unit表示、`.env`類、
  新パッケージ一覧、復旧manifestをroot専用で保存します。**画像・DB・旧コードのバックアップは含みません。**
- `90-directory-handover.conf` を既存unitのdrop-inとして作成し、systemdの検証後に起動します。
- `/openapi.json` の `/upload` 定義、サービスの稼働状態、サービス自身が検査ポートをlistenしていることを確認します。
  起動・検証失敗時は追加したdrop-inを除去し、元が稼働中だったサービスを再起動します。
- 自動起動のenable/disable状態は変更しません。元が無効なら、引継ぎ後も無効です。

既存サービス名が異なる場合は全コマンドに `--service 実際の名前` を指定します。
クラウドの待受ポートは既存 `.env` またはunitの `PORT` のままです。
8000以外なら `--apply --port 8001` のように検査ポートも合わせます。
起動に時間がかかる場合は `--timeout 600` を指定できます。

既存の独自ExecStart引数（TLS、workers等）は引き継ぎません。標準の `python server.py` が対象です。
EnvironmentFile、DynamicUser、chroot、simple/exec以外のサービスは自動移行を拒否します。
独自のcron、timer、監視、Nginxの静的ファイルパス、バックアップ・デプロイジョブ、SSH設定は
自動変更しないため、旧ディレクトリ参照を点検してください。IP・URL・ポートを維持するなら
送信元やリバースプロキシの接続先変更は通常不要です。

`transfer_receiver.py --role cloud` はエッジの画像・稼働通知、satosの画像・動画・カメラ状態情報を受信します。
新コードの `video_receipts.py` も配置してください。
既存の `wild-animal-cloud-sftp-inbox.service` があれば、旧 `.env.transfer` と受信領域を維持し、
起動パスを新コードへ切り替えます。別名は `--sftp-service 実際の名前` で指定します。
APIより先にimporterを停止し、APIの正常応答後、元が稼働中だったimporterを起動します。
未登録のimporterを新規作成・enableすることはありません。
新規導入時は [SFTP導入手順](../../deploy/SFTP_DEPLOYMENT.md) に従い、
SSHアカウント・鍵・権限と `.env.transfer` を準備して `setup_sftp_inbox.sh` を実行します。
移行済み環境の新規登録には、新venvと旧 `.env.transfer` のパスを明示してください。

## 3. 引継ぎ確認と復旧

```bash
sudo systemctl status wild-animal-server-main.service
sudo journalctl -u wild-animal-server-main.service -n 100 --no-pager
curl --fail http://127.0.0.1:8000/openapi.json
```

管理画面の「引き継ぎチェック」で保存先・画像数・カメラ設定を比較し、
既存画像の閲覧、カメラ・ユーザー権限、設定保存先、モデル読込、SpeciesNetの待ちジョブを確認します。
実カメラ→エッジ→クラウドの画像を1サイクル送り、受領・推論・分類・通知と重複送信時の扱いを確認します。
API疎通だけでは推論や通知の成功は保証できません。管理画面の一括分類は必要に応じて手動再開します。
最後に送信を再開し、保守時間内に再起動後の自動起動も確認してください。

問題があれば送信と管理画面操作を再び止め、スクリプトが表示した復旧先で実行します。

```bash
sudo bash "$SCRIPT" --rollback '/var/backups/wild-animals-handover/cloud-実際の日時-PID'
```

元のunit・有効化状態はそのままで、追加したdrop-inだけを除去します。
復旧後は旧サービスのログと疎通を確認してください。drop-inを手編集した場合は自動削除を拒否します。
新コードで受信したデータ・進んだDBジョブ・変更済み `.env` は巻き戻しません。
旧コードで読めないデータ変更があった場合や共有モジュールまで戻す場合は、事前バックアップからの復旧が必要です。
旧アプリ・データ・旧venvは受入完了後も、保管方針を決めるまで削除しないでください。

既存の `setup_cloud_services.sh` は旧配置・本番/テスト一括セットアップ用です。
今回の本番移行にはこの `migrate_production.sh` を使用してください。

systemdの引用・引数の扱いは [systemd.service](https://www.freedesktop.org/software/systemd/man/247/systemd.service.html)
と [systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec) に従っています。
