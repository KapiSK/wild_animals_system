# 本番からテストへの手動データ同期

テスト実機で実行します。本番は `slab@163.44.111.69` の
`/home/slab/prod_env/wild_animals_system/original_server/`、
同期先は `~/test_web/wild_animals_system/original_server/` が既定です。
SSHユーザーが異なる場合は `--host ユーザー名@163.44.111.69` を付けます。
両側に rsync、テスト側に Python 3 とSSH鍵による接続が必要です。
初回は `ssh slab@163.44.111.69` で接続先を確認して終了してください。

## 前提

テスト側のコードを今回の版に更新してください。通常の保存先配置を使う構成向けです。
両側で UPLOAD_DIR / PROCESSED_DIR / VIDEO_DIR / EVENT_METADATA_DIR /
MAC_MAPPING_FILE を独自のパスに変えている場合は、この手順を使う前に保存先を合わせてください。
systemd の環境変数による指定も確認してください。本番の設定ファイルや認証情報は取得しません。
テスト側の別プロセス起動や送信テストも止めてから反映します。

```bash
cd ~/test_web/wild_animals_system
# 差分のみ表示。データは変更しない
python3 original_server/tools/sync_production_data.py

# 反映時だけテストサービスを停止
sudo systemctl stop wild-animal-server-local
python3 original_server/tools/sync_production_data.py --apply

# 同期が正常終了したことを確認して起動
sudo systemctl start wild-animal-server-local
sudo systemctl status wild-animal-server-local --no-pager
```

同期スクリプトは sudo を付けず、テストサービスと同じユーザーで実行します。
権限エラー、容量不足、転送中の本番ファイル削除などで失敗した場合は、
テストを停止したまま原因を解消し、再実行してください。失敗時は一部反映済みの場合があります。

## 同期の範囲

- 画像・処理画像・動画・観測メタデータ・SpeciesNet結果・手動確認結果・カメラ位置・mac_mapping.json。
- 本番側を読み取るだけです。本番を停止しないため、厳密な同時点のスナップショットではありません。
  転送中に更新された記録は次回の同期で取り込みます。
- テストにだけあるファイルは残します。同じパスのファイルは本番の内容を優先します。
  mac_mapping.json もファイル単位で置換するため、テスト専用のID対応は旧版バックアップを参照してください。
- 上書き前のファイルは `~/test_web/wild_animals_system/sync_backups/<日時>/` に保存します。
  これは変更前ファイルのバックアップで、全体バックアップではありません。
  新規追加ファイルの自動取り消し機能はありません。
- .env、アカウント、通知先、通知設定、ジョブDB、テレメトリー、処理進捗、コードはコピーしません。
  統計はコピーした観測記録から集計されます。ジョブ状態・稼働状況は本番とは一致しません。
  既存テストDB内のジョブは残るため、再開後にテスト側で処理が進む場合があります。

## メール通知

反映時にテスト側へ `.disable_notifications` を作成します。
このファイルがある間はカメラ設定や送信テストの指定にかかわらずメール送信をスキップします。
本番の通知には影響しません。スキップした通知は後から自動再送されません。
通知テストを再開する場合は、テスト側の宛先を確認してからこのファイルを削除してください。

起動後は管理設定の「引き継ぎチェック」、画像一覧・統計・地図で取り込みを確認します。
繰り返し同じコマンドで更新できます。容量に応じてバックアップを別途管理してください。
