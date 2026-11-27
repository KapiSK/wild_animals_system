# オリジナルサーバー (外部サーバー) - MegaDetector版

## 観測ダッシュボード

サーバーを再起動してログインすると `/dashboard` が開きます。画像・動画は `/gallery`、管理設定は `/admin` から利用できます。既存の受信・推論・メール通知の設定変更は不要です。

- 動物観測イベント数、確認済み動物種数、観測地点数、種名未分類件数を表示。
- 動物種別・地点別・時間帯別・曜日別・日別の集計。期間、地点、動物種で絞り込み可能。
- 観測一覧から画像・動画を確認し、管理者が種名（複数可）とメモを記録。
- 絞り込み条件に一致する全イベントをUTF-8 BOM付きCSVで出力。
- 閲覧ユーザーには許可されたカメラの記録・統計・選択肢のみ表示。

集計単位は **カメラごとの撮影イベント** です。画像枚数や動物の個体数ではありません。複数種を記録した場合は各種に1件ずつ加算します。MegaDetectorの `animal` は種の識別ではないため、SpeciesNetで種を推定します。手動確認済み種名を優先し、未確認の場合はAI推定を使用します。「確認種のみ」では未確認イベントを未分類として扱います。人だけの検出は動物観測数に含めません。

地点はカメラIDです。時間は既存の `cycle_time` を使用し、タイムゾーンのない日時はJSTと解釈します。現在のデータではクラウド側の検知日時の場合もあるため、正確な撮影時刻とは限りません。日時不明は時間集計および期間指定時に除外します。稼働時間で補正した出現率や生息密度ではありません。

記録は `EVENT_METADATA_DIR` の隣の `observation_annotations/<camera>/<event>.json` に保存します。バックアップ時にはこのフォルダーも含めてください。推論メタデータと分離しているため再推論で上書きされません。イベント削除後の記録は集計されませんが、注釈ファイルは保持されます。イベントIDは再利用しないでください。読み込めないメタデータ・注釈ファイルは対象外として画面に件数を表示します。

UIは外部のチャートライブラリやCDNに依存しません。画面幅とOSの配色設定に対応します。旧ギャラリーは未使用の表示スタイルを削除し、表示中のみ30秒ごとに更新します。画像の追加がなくても解析メタデータの変更を反映します。

統計関連API（既存のログイン認証を使用）:

| API | 用途 |
| --- | --- |
| `GET /api/statistics` | 集計とページ付き観測一覧 |
| `GET /api/statistics/export` | 同条件の全イベントCSV |
| `PUT /api/observations/{camera}/{event}` | 管理者による種名・メモ保存 |

共通クエリは `start` / `end`（YYYY-MM-DD、両端を含む）、`camera`、`species`、`include_ai`（標準true）。一覧は `page`（1から）、`page_size`（標準24、最大100）を指定できます。保存JSONの例は `{"species":["ニホンジカ"],"note":"林道沿い"}` です。`species: []` で手動記録を解除し、AI推定（なければ未分類）に戻ります。CSVは分類元とAI推定種も出力します。

## SpeciesNetによる自動分類

サーバーの仮想環境で `pip install -r requirements.txt` を実行し、サーバーを再起動してください。SpeciesNetパッケージはAPIの互換性のため `5.0.6` に固定しています。設定例は `.env.speciesnet.example` です。有効化は標準でtrueです。

- 新しく推論する画像が対象です。既存の完了済み画像は自動で再分類しません。
- 元画像と既存のMegaDetectorの動物検出枠を使い、SpeciesNet v4.0.3aの分類部分だけを実行します。人・車は分類しません。1画像内に複数の動物がいる場合も各枠を処理します。
- 通知経路は `動物検出 → イベント集計 → 通知キュー` です。集計後に別の永続キューへ分類ジョブを登録し、専用の子プロセスが処理します。通知はモデルのダウンロード・読み込み・分類完了を待ちません。サーバー起動時に子プロセスを自動起動し、異常終了時は再起動、サーバー終了時は停止します。
- 初回の動物分類時に子プロセスでモデルをダウンロードし、以後はメモリー上で再利用します。分類待ちの間も通知は進みます。画像の外部送信はありません。公式ライブラリの資源準備ではMegaDetector重みも取得される場合がありますが、追加の動物検出推論は行いません。
- 分類側は標準で **CPU・1スレッド・同時1ジョブ** です。`SPECIESNET_DEVICE` が未指定または空欄ならCPUを使い、`SPECIESNET_CPU_THREADS`（標準1）で分類プロセスのCPUスレッド数を指定できます。検出プロセスのスレッド設定は変更しません。専用GPUがある場合は `SPECIESNET_DEVICE=cuda:1` などを明示できます。同じGPUやCPU・メモリー・ディスクを共有する負荷は残るため、実機の通知遅延が全く変化しないことまでは保証しません。通常の単一Uvicornプロセスで運用してください。複数Uvicornプロセスでは分類プロセスもその数だけ起動します。
- 上位3候補、分類スコア、学名、モデル識別子、判定閾値、分類日時、処理状態は `EVENT_METADATA_DIR` の隣の `speciesnet_results/<camera>/<event>/` に画像ごとに保存します。このフォルダーもバックアップ対象です。イベントのメタデータと受信パイプラインの検出結果には分類待ち状態を残し、統計APIが後から分類結果を読み合わせます。旧方式の `event_metadata.speciesnet` も読み込めます。分類結果は集計メタデータの再保存で上書きされません。
- 最上位が種レベルで、スコアが `SPECIESNET_MIN_CONF`（標準0.8）以上の場合だけAI推定種として採用します。属・科レベル、低スコア、失敗は未分類のまま残し、上位候補は閲覧できます。0.8は暫定設定であり、正解率80%を意味しません。
- 今回は分類器単独の推定です。国別の地理条件補正・SpeciesNet ensembleの分類階級への繰り上げは行いません。対象地域にいない種が候補になる場合もあります。学名が対応する主要種のみ和名表示し、それ以外はモデルの英名で表示します。
- ダッシュボードの「AI候補・分類状態」で分類待ち・候補・スコアを確認できます。「最新の情報に更新」で完了後の結果を反映できます。「AI推定を含む／確認種のみ」を切り替えて集計できます。管理者の手動確認記録は上書きしません。
- モデル未導入、ダウンロード失敗、推論エラーがあっても検出結果を保存し、通知キューを独立して処理します。分類失敗は画面とログに記録し、SQLiteの `species` ジョブとして時間を空けて自動再試行します（最大待機1時間、分類器側には60秒の再試行抑制あり）。再起動時は未完了ジョブを再開します。処理中に停止したジョブは最大約120秒のリース期限後に再取得します。元画像が削除された場合はエラー記録を残して終了し、イベント自体が削除済みなら分類を省略します。元画像は分類が完了するまで保持してください。メール本文は従来の検出ラベルのままです。分類完了による追加メールは送りません。
- `SPECIESNET_ENABLED=false` で分類を無効にできます。保存済みのAI結果を統計から除外する場合は画面の集計条件も変更してください。

公式資料: [SpeciesNet](https://github.com/google/cameratrapai)、[分類器とモデルの説明](https://github.com/google/cameratrapai/blob/main/advanced_topics.md)。分類器はApache-2.0ライセンスの公式実装を利用します。

リポジトリルートからの検証（推論モデルの読み込みや通知送信は不要）:

```bash
python -m unittest discover -s original_server/tests -v
```

このサーバーはエッジデバイスから画像を受信し、**MegaDetector v5a** を用いて動物を検出し、処理済みの画像を添付してメール通知を行います。

## 必要要件

- Python 3.10〜3.13（3.11または3.12推奨）
- Linux (Ubuntu/Debian推奨)

## Linuxでの運用セットアップ

### 1. 環境構築

必要なパッケージとPythonライブラリをインストールします。

```bash
# システムの更新とvenvのインストール
sudo apt update && sudo apt upgrade -y
sudo apt install python3-venv git -y

# プロジェクトディレクトリの作成 (例: /opt/wild_animals)
sudo mkdir -p /opt/wild_animals
sudo chown $USER:$USER /opt/wild_animals
cd /opt/wild_animals

# (コードをここに配置します - git clone または scp等で)
# ここでは original_server ディレクトリ配下にコードがあると仮定します

cd original_server

# 仮想環境の作成と有効化
python3 -m venv venv
source venv/bin/activate

# 依存ライブラリのインストール
pip install --upgrade pip
pip install -r requirements.txt
```

### 2. 環境設定

`.env` ファイルを作成して設定を行います。

```bash
nano .env
```

内容例:

```env
UPLOAD_DIR=received_images
PROCESSED_DIR=processed_images

# メール設定
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SENDER_EMAIL='slabwildanimals@gmail.com'
SENDER_PASSWORD='cxwi qepd joxx mpbi'
RECIPIENT_EMAIL='25w6039c@shinshu-u.ac.jp'
```

### 3. ファイアウォール設定 (UFW)

ポート8000を開放します。

```bash
sudo ufw allow 8000/tcp
sudo ufw reload
```

### 4. 自動起動の設定 (Systemd)

サーバーが常にバックグラウンドで起動し、再起動時にも自動的に立ち上がるようにします。

1. サービスファイルの作成

   ```bash
   sudo nano /etc/systemd/system/wild-server.service
   ```

2. 以下の内容を記述します (パスやユーザー名は環境に合わせて変更してください):

   ```ini
   [Unit]
   Description=Wild Animals Detection Server
   After=network.target

   [Service]
   User=ubuntu
   Group=ubuntu
   WorkingDirectory=/opt/wild_animals/original_server
   Environment="PATH=/opt/wild_animals/original_server/venv/bin"
   ExecStart=/opt/wild_animals/original_server/venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000
   Restart=always
   RestartSec=5s

   [Install]
   WantedBy=multi-user.target
   ```

   ※ `User` はあなたのLinuxユーザー名 (例: `ubuntu`, `pi`, `root` など) に変更してください。

3. サービスの有効化と起動

   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable wild-server
   sudo systemctl start wild-server
   ```

4. ステータスの確認

   ```bash
   sudo systemctl status wild-server
   ```

### 5. ログの確認

サーバーの動作ログを確認するには以下のコマンドを使用します。

```bash
# リアルタイムでログを表示
journalctl -u wild-server -f
```

## エッジデバイスの設定

Raspberry Pi (エッジサーバー) 上で `.env` を更新し、このサーバーを指定してください：

```env
MAIN_SERVER_URL=http://<外部サーバーのIPアドレス>:8000/upload
```
