# エッジ本番サーバーのディレクトリ移行

対象は `test2/KD_pi_server` → `test2/system v2.0/KD_pi_server` です。
実際のフォルダ名は **`system v2.0`** です。PiなどのLinux/systemd環境で実行します。
クラウド側の移行・受信確認を先に済ませ、エッジは1台ずつ切り替えます。

## 引継ぎ方針

`migrate_production.sh` はコードと専用の新規 `venv-handover` を新ディレクトリへ切り替え、
既存の `wild-animal-edge-main.service` を維持します。
サービスユーザー、グループ、自動起動状態、再起動ポリシーを保持します。
別名（旧 `wild-animals.service` 等）なら各コマンドに `--service 実際の名前` を指定してください。
同じポートを使う別サービスが併存していないことも確認してください。

**画像・DB・設定・モデルは旧保存先のままです。旧フォルダを削除しないでください。**
DBの画像絶対パスと未送信ジョブを維持するため、データの移動・コピー・一括置換は行いません。
WorkingDirectoryと `WILD_ANIMAL_STATE_DIR` を旧ディレクトリに固定し、次を引き継ぎます。

| 引き継ぐもの | 確認事項 |
| --- | --- |
| 旧 `.env` | API_TOKEN、MAIN_SERVER_URL、LOCAL_MODE、CLOUD_TRANSFER_MODE、閾値・保持期間等を維持。新フォルダの `.env` は使用しません |
| `uploads` / UPLOAD_DIR | 画像・カメラログ・一時ファイルを維持 |
| `pipeline.sqlite3` / PIPELINE_DB | WAL/SHM・推論待ち・送信待ち・受領記録を同じ場所で使用 |
| `best.onnx` / EDGE_MODEL_PATH | 相対パスは旧作業ディレクトリを基準に解決。モデルの再取得は行いません |
| `edge_server.log` | 引き続き旧作業ディレクトリに出力 |
| 旧 `.env.transfer` とSFTP受信領域 | 既存SFTP importerがある場合のみ起動パスを更新。TRANSFER_ROOT・鍵・SSHアカウント・権限は維持 |

データ自体を新ディレクトリへ集約する場合は、別途データ移行を計画してください。

## 1. 配置前の準備

Git更新前の旧ファイル退避には[旧アプリ退避手順](../../deploy/OLD_APP_BACKUP.md)の `edge` を使用できます。

1. 保守時間にカメラ送信を止め、未送信画像がカメラ側に保持されることを確認します。
   SFTPの新規アップロードも止めてください。スクリプトはsshdやカメラの電源を操作しません。
2. `sudo systemctl cat wild-animal-edge-main.service` と、使用中なら
   `sudo systemctl cat wild-animal-edge-sftp-inbox.service` を確認します。
   独自ポート、追加引数、環境変数、drop-in、古い重複サービスを点検します。
3. **Git更新前に**旧コード、旧venv、`.env`類、モデル、リポジトリ直下の共有モジュール、
   SSH鍵・設定、画像・DB・SFTP領域をバックアップします。
   書き込み元を停止してスナップショット等で整合性を確保し、SQLite本体だけを稼働中にコピーしないでください。
4. 新コード、`deploy/migrate_production.py`、ルートの `pipeline_common.py`、`transfer_receiver.py`、
   `transfer_protocol.py`、`file_transfer.py`、`node_health.py` を配置します。
   Git更新で消える旧 `main.py` 等のコードは復旧用コピーから残してください。
   旧Pythonと旧コードがない場合、実行中プロセスが残っていても復旧できないためチェックで拒否します。
5. `df -h` と `df -i` で新venvと一時ダウンロード分の容量を確認します。
   `python3`、`python3-venv`、`runuser`、systemdと、既存セットアップで使用する
   `python3-opencv`、`python3-numpy`、`libgl1`、`libglib2.0-0` が必要です。
   この移行スクリプトはaptやOS更新を実行しません。

## 2. 事前確認・準備・切替

以下の `/home/operator/test2` を実機の絶対パスに変更します。
チェックアウト名は `wild_animals_system` 等でも構いません。空白を含むパスは引用符で囲みます。

```bash
REPO='/home/operator/test2'
SCRIPT="$REPO/system v2.0/KD_pi_server/migrate_production.sh"
OLD="$REPO/KD_pi_server"

# 読み取り専用。オプション省略時も --check
sudo bash "$SCRIPT" --check --old-dir "$OLD"

# 旧サービスは止めず、新しい仮想環境を作る
sudo bash "$SCRIPT" --prepare --old-dir "$OLD"

# 保守時間に切替。モデル・依存関係を検査してから停止する
sudo bash "$SCRIPT" --apply --old-dir "$OLD"
```

`--old-dir` 省略時はリポジトリ直下の `KD_pi_server` です。
旧配置が `pi` なら `--old-dir "$REPO/pi"` と実際の `--service` を指定します。
旧WorkingDirectoryが指定先と一致しない場合は処理を中止します。
8000以外で運用している場合、切替時に `--port 既存ポート` を必ず指定します。
モデル読込が遅い場合は `--timeout 600` を追加できます。

venvは作り直します。移動したvenvのactivate/pip等には旧絶対パスが残るため、再利用しません。
Pi版のセットアップと同じ `constraints-pi-cpu.txt` を使い、CPU版torch/torchvisionを先に導入します。
一時ダウンロードは新venv内、pipキャッシュは無効です。wheel不在や容量不足は切替前に失敗します。
本番と同じOS/CPUで依存関係を検証し、必要ならレビュー済み制約を
`--prepare --constraints /absolute/path/constraints.txt` で追加してください。
失敗したvenvは自動削除しません。再試行時は新しい `--venv /absolute/path/venv-handover-retry` を
`--prepare` と `--apply` の両方に指定します。

既存SFTP importerがある場合は旧 `.env.transfer` が必須です。
別名なら `--sftp-service 実際の名前` を指定します。
APIより先にimporterを停止し、APIが正常応答した後、元が稼働中だったimporterを起動します。
元が停止中だったimporterは停止したままです。未登録のサービスを新規作成・enableすることはありません。
importerのWorkingDirectoryも維持するため、TRANSFER_ROOTが相対パスでも基準は変わりません。

## 3. 対応範囲と手動点検

既存の標準 `uvicorn main:app` の起動を新venv・新コードに置き換えます。
独自のTLS・workers・reload等のExecStart引数は引き継ぎません。
EnvironmentFile、DynamicUser、chroot、simple/exec以外のunitは個別の移行が必要です。
カメラのIP/mDNS・送信URL、API_TOKEN、SSHアカウント、chroot、authorized_keys、
known_hosts、inboxの所有権は変更しません。cron、timer、監視、バックアップ・デプロイ処理のパスは別途点検します。

カメラ→エッジの画像・ログ受信、エッジ→クラウドの画像・稼働通知送信にSFTPを使用できます。
`CLOUD_TRANSFER_MODE=sftp` の場合、切替前にParamikoと送信設定・鍵ファイルを検査します。
クラウドのimporter、SSHアカウント、known_hosts、権限は
[SFTP導入手順](../../deploy/SFTP_DEPLOYMENT.md) に従って準備し、実転送を確認してください。
既存のHTTP設定は維持します。SFTPを新規導入する場合は運用中の旧 `.env` を更新します。
`wild-animal-edge-ftp.service` が存在する場合は切替を拒否します。

## 4. 動作確認・受入

```bash
sudo systemctl status wild-animal-edge-main.service
sudo journalctl -u wild-animal-edge-main.service -n 100 --no-pager
curl --fail http://127.0.0.1:8000/healthz
# 既存SFTP importerを使用している場合のみ
sudo systemctl status wild-animal-edge-sftp-inbox.service
sudo journalctl -u wild-animal-edge-sftp-inbox.service -n 100 --no-pager
```

自動確認はサービス自身のlistenポートと `/healthz` の連続正常応答です。
さらに実カメラから1サイクルを送信し、受領・画像保存・推論・クラウド転送・受領記録を確認します。
未送信キューが処理されること、重複送信で二重処理しないこと、クラウドで画像と分類が確認できることを点検します。
`LOCAL_MODE=True` やHTTP送信先未設定では転送されないため、本番設定を確認してください。
SFTPはincoming→receipts/status、再送、権限も確認します。
送信を再開した後、保守時間内に再起動後の自動起動も確認してください。

## 5. 復旧

切替前に `/var/backups/wild-animals-handover/edge-日時-PID/` へunit表示、`.env`類、
新パッケージ一覧、復旧manifestをroot専用で保存します。
**この退避には画像・DB・旧コード・モデルを含みません。事前バックアップは別途必要です。**
切替失敗時は専用drop-inを除去し、元が稼働中だったサービスを再起動します。
手動で戻す場合は送信を止め、実際に表示されたバックアップ先を指定します。

```bash
sudo bash "$SCRIPT" --rollback '/var/backups/wild-animals-handover/edge-実際の日時-PID'
```

enable/disable状態は移行時も復旧時も変更しません。
旧設定へ戻した後はログと疎通を確認してください。drop-inを手編集していた場合は自動削除を拒否します。
受信済み画像・DBの進捗・変更済み `.env` は巻き戻しません。
旧コードが読めないデータ変更や共有モジュールの復旧は、事前バックアップから個別に対応します。
旧データ・旧venvは、受入完了後も保管方針を決めるまで残します。

今回の移行には `setup_pi_services.sh` の再実行ではなく、この専用スクリプトを使ってください。
初期セットアップと移行では `.env`・保存先・サービスの扱いが異なります。

systemdの引用・引数の扱いは [systemd.service](https://www.freedesktop.org/software/systemd/man/247/systemd.service.html)
と [systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec) に従っています。
