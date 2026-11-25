# オリジナルサーバー (外部サーバー) - MegaDetector版

## 観測ダッシュボード

サーバーを再起動してログインすると `/dashboard` が開きます。画像・動画は `/gallery`、管理設定は `/admin` から利用できます。既存の受信・推論・メール通知の設定変更は不要です。

- 動物観測イベント数、確認済み動物種数、観測地点数、種名未分類件数を表示。
- 動物種別・地点別・時間帯別・曜日別・日別の集計。期間、地点、動物種で絞り込み可能。
- 観測一覧から画像・動画を確認し、管理者が種名（複数可）とメモを記録。
- 絞り込み条件に一致する全イベントをUTF-8 BOM付きCSVで出力。
- 閲覧ユーザーには許可されたカメラの記録・統計・選択肢のみ表示。

集計単位は **カメラごとの撮影イベント** です。画像枚数や動物の個体数ではありません。複数種を記録した場合は各種に1件ずつ加算します。MegaDetectorの `animal` は種の識別ではないため、種名の未入力記録は「未分類の動物」と表示します。種名の自動識別は行いません。人だけの検出は動物観測数に含めません。

地点はカメラIDです。時間は既存の `cycle_time` を使用し、タイムゾーンのない日時はJSTと解釈します。現在のデータではクラウド側の検知日時の場合もあるため、正確な撮影時刻とは限りません。日時不明は時間集計および期間指定時に除外します。稼働時間で補正した出現率や生息密度ではありません。

記録は `EVENT_METADATA_DIR` の隣の `observation_annotations/<camera>/<event>.json` に保存します。バックアップ時にはこのフォルダーも含めてください。推論メタデータと分離しているため再推論で上書きされません。イベント削除後の記録は集計されませんが、注釈ファイルは保持されます。イベントIDは再利用しないでください。読み込めないメタデータ・注釈ファイルは対象外として画面に件数を表示します。

UIは外部のチャートライブラリやCDNに依存しません。画面幅とOSの配色設定に対応します。旧ギャラリーは未使用の表示スタイルを削除し、表示中のみ30秒ごとに更新します。画像の追加がなくても解析メタデータの変更を反映します。

統計関連API（既存のログイン認証を使用）:

| API | 用途 |
| --- | --- |
| `GET /api/statistics` | 集計とページ付き観測一覧 |
| `GET /api/statistics/export` | 同条件の全イベントCSV |
| `PUT /api/observations/{camera}/{event}` | 管理者による種名・メモ保存 |

共通クエリは `start` / `end`（YYYY-MM-DD、両端を含む）、`camera`、`species`。一覧は `page`（1から）、`page_size`（標準24、最大100）を指定できます。保存JSONの例は `{"species":["ニホンジカ"],"note":"林道沿い"}` です。`species: []` で種名を解除できます。

リポジトリルートからの検証（推論モデルの読み込みや通知送信は不要）:

```bash
python -m unittest discover -s original_server/tests -v
```

このサーバーはエッジデバイスから画像を受信し、**MegaDetector v5a** を用いて動物を検出し、処理済みの画像を添付してメール通知を行います。

## 必要要件

- Python 3.8以上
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
