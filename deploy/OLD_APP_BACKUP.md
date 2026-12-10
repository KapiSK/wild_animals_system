# Git更新前の旧アプリ退避

各本番機のLinux上で `backup_old_app.sh` を使います。既定の `--check` は退避対象を表示し、`--backup` は書き込み元が停止していることを確認してGNU tarで保存します。スクリプト自体はサービスを停止・起動しません。

**保存するもの**は、旧アプリディレクトリ全体（隠しファイル、venv、そこにある画像・SQLite・モデルを含む）と、リポジトリ直下の `*.py` です。配下のシンボリックリンクはリンクとして保存します。外部venv・モデル・DBの保存ディレクトリ・SFTP受信領域などは `--include 絶対パス` で追加してください。外部DBはWAL/SHMも含むディレクトリ単位で指定します。systemd、SSH鍵・設定、外部ストレージは個別に対象を確認してください。退避先にはデータ全体を非圧縮で格納できる空き容量が必要です。

## 本番で実行する順序

1. **pullする前に**、このスクリプト1本を管理PCから本番機の自分専用ディレクトリへコピーします。以下は `$HOME/backup_old_app.sh` に配置した例です。本番チェックアウト内で実行します。

   ```bash
   REPO=$(git rev-parse --show-toplevel)
   SCRIPT="$HOME/backup_old_app.sh"
   ROLE=cloud  # エッジでは edge、satosでは satos
   ARGS=("$ROLE" --repo "$REPO")
   bash "$SCRIPT" "${ARGS[@]}" --check
   ```

2. `systemctl show 実際のサービス名 -p WorkingDirectory -p ExecStart -p User --no-pager` と稼働中の設定を確認します。旧配置の既定はクラウド `original_server`、エッジ `KD_pi_server`、satos `satos` です。差があれば `ARGS` に `--old-dir` と `--service` を追加します。担当フォルダ外のモデルなども同じ配列に追加してから再度 `--check` します。退避先は既定で `/var/backups/wild-animals-old-app`、別ディスクなら `--output` で指定します。

3. 保守時間に送信・設定変更を一時停止し、APIやworker、受信サービスなど対象ファイルへの書き込み元を停止します。別名のimporterや独自workerは `--writer サービス名` を追加します。スクリプトが状態を確認するサービスは `--check` の出力に表示されます。timer・cron・他機器のSFTP書き込みも運用側で止めてください。

   ```bash
   sudo bash "$SCRIPT" "${ARGS[@]}" --backup
   ```

4. **終了コード0と `Verified backup` を確認してから**Git更新に進みます。元ファイルとtarを照合し、実行ごとの専用ディレクトリに `old-app.tar` と `SHA256SUMS` を作ります。失敗した実行の成果物は復旧用に使わず、原因を解消して再実行してください。稼働中だったサービス名を控え、後続の移行で意図した稼働状態に戻します。

## 確認・復旧

退避先を管理者権限で開き、`sha256sum -c SHA256SUMS`、`tar -tf old-app.tar | less` で検査します。格納名は実機の絶対パスから先頭の `/` を除いたものです。復旧時はまず確認用ディレクトリへ展開します。

```bash
# 退避先でrootとして実行
RESTORE=$(mktemp -d)
tar --acls --xattrs --numeric-owner -xpf old-app.tar -C "$RESTORE"
```

Git更新で旧コードが消えた場合は、展開先で確認した旧コード・旧venvを**元と同じ絶対パス**に戻します。移行後に進んだDB・画像まで上書きすると、その期間の受信分が失われます。データの復元が必要な場合は書き込み元を停止し、復元時点を決めてください。`migrate_production.sh --rollback` の引数には、移行時に表示されたhandoverディレクトリを使います。このtarは旧ファイルの復旧用です。
