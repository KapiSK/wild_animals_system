# Edge Server

本番カメラ→PiはFTPです。自作機は共通ユーザー、既製品は1台1ユーザーで設定します。[カメラのFTP受信手順](CAMERA_FTP.md)

既存本番環境を旧ディレクトリから引き継ぐ場合は、[本番移行手順](PRODUCTION_MIGRATION.md) と `migrate_production.sh` を使用してください。

カメラ→Pi→クラウドをSFTPで接続する設定は [SFTP運用手順](../../deploy/SFTP_DEPLOYMENT.md) を参照してください。エッジの画像と稼働通知をクラウドへ送り、保存完了通知を確認します。satosの導入手順も同資料から参照できます。

## system v2.0 のサービスセットアップ

Pi上の配置は `wild_animals_system/system v2.0/KD_pi_server` です。
`wild_animals_system` 直下に `pipeline_common.py`、`transfer_receiver.py`、`transfer_protocol.py`、`file_transfer.py` も配置してください。
親フォルダから実行します（パスはスクリプト自身の場所から解決します）。

```bash
sudo bash "wild_animals_system/system v2.0/KD_pi_server/setup_pi_services.sh"
```

仮想環境と `wild-animal-edge-main.service`（8000番）を作成して再起動します。
APIの `PYTHONPATH` にリポジトリ直下を設定します。旧prod_env/ex_envの探索は行いません。
既存の `.env` は保持します。新規作成時はランダムなAPI_TOKEN、LOCAL_MODE=True、
CLOUD_TRANSFER_MODE=http、EDGE_MODEL_PATH=../../models/best.onnxを設定します。
モデルを `wild_animals_system/models/best.onnx` に配置するか、`.env` を変更してください。
モデルの相対パスは `KD_pi_server` 基準です。

SFTP受信サービスも登録する場合は、CAMERA_SFTP.mdに従ってSSHユーザー・鍵・保存先権限を
準備したうえで、以下を実行してください。SSHの設定自体はスクリプトでは行いません。

```bash
cp -n "wild_animals_system/system v2.0/KD_pi_server/.env.sftp-inbox.example" \
  "wild_animals_system/system v2.0/KD_pi_server/.env.transfer"
nano "wild_animals_system/system v2.0/KD_pi_server/.env.transfer"
```

API_TOKENを `.env` と一致させ、セットアップスクリプトを再実行すると、
`wild-animal-edge-sftp-inbox.service` も登録・再起動します。
`.env.transfer` がなければSFTPサービスは変更しません。

```bash
curl --fail http://127.0.0.1:8000/healthz
sudo systemctl status wild-animal-edge-main.service
journalctl -u wild-animal-edge-main.service -n 50 --no-pager
# SFTPサービスを登録した場合
journalctl -u wild-animal-edge-sftp-inbox.service -n 50 --no-pager
```

サービス登録後、モデル読み込みと実際の受信成功を確認してください。
以下の旧ガイドより、この節の配置・コマンドを優先してください。

### Piでの容量不足を防ぐ依存インストール

セットアップは公式CPUインデックスからPyTorchとTorchVisionを先に導入します。
`constraints-pi-cpu.txt` でCPU版の組み合わせを固定し、後続のUltralyticsの
依存解決でCUDA版へ切り替わらないようにします。このファイルもPiへ配置してください。
全pipインストールでキャッシュを無効化し、一時保存先をKD_pi_server内の
`.pip-tmp` に指定します。対応CPU wheelがない場合はエラーで停止します。
既にダウンロードされたpipキャッシュは自動削除しません。

容量不足から再実行する際は、親フォルダから次を実行します。

```bash
df -h . /tmp
df -i . /tmp
"wild_animals_system/system v2.0/KD_pi_server/venv/bin/python" -m pip cache purge
sudo bash "wild_animals_system/system v2.0/KD_pi_server/setup_pi_services.sh"
```

`pip cache purge` は現在のユーザーのpipダウンロードキャッシュを削除します。
画像・モデル・インストール済みパッケージは削除しません。
空き容量がなお不足する場合は、使用量を確認してから不要なデータを整理してください。

## KD_edge_camとの連携

カメラからのSFTP受信は [CAMERA_SFTP.md](CAMERA_SFTP.md) を参照してください。
現在のモデル既定は `best.onnx` です。以下の旧ガイドにある `pi` のパス、モデル自動ダウンロード、未配置のテスト・サービスファイルは現行構成に合わせた更新が必要です。

Raspberry Pi向けエッジサーバーのsetup/実行ガイドです。
動物検出機能と画像転送機能を提供します。

## 1. 環境構築

### 必須要件

- Python 3.8+
- Raspberry Pi (または Linux/Windows/Mac 環境)

### セットアップ手順

プロジェクトディレクトリ (`pi`) に移動し、仮想環境を作成して依存パッケージをインストールします。

```bash
cd pi

# 仮想環境の作成と有効化 (推奨)
python3 -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 依存ライブラリのインストール
pip install -r requirements.txt
```

初回実行時に、物体検出モデル (`yolov8n.pt`) が自動的にダウンロードされます。

## 2. 実行 (デバッグ) 方法

### サーバーの手動起動

開発やデバッグの際は、以下のコマンドでサーバーを起動します。

```bash
# --reload: コード変更を検知して自動で再起動します
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

> **Uvicornについて**:
> 高速なASGIサーバーです。本番環境でもこれを使用します。

### 動作確認 (テスト)

サーバーが起動している状態で、テストスクリプトを実行して動作を確認します。

```bash
# 別のターミナルで実行
python test_server.py
```

10件のリクエストが送信され、ログに検出結果が表示されれば正常です。

## 3. サービス化

Raspberry Pi起動時に自動的にサーバーが立ち上がるように設定します。

### 設定手順

1. **サービスファイルの配置**
   `wild-animals.service` を `/etc/systemd/system/` へリンクします。
   ※ ファイル内のパス (`/home/slab/wild-animals/...`) が実際の環境と合っているか確認してください。

   ```bash
   sudo ln -s $(pwd)/wild-animals.service /etc/systemd/system/wild-animals.service
   ```

2. **有効化と起動**

   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable wild-animals.service
   sudo systemctl start wild-animals.service
   ```

3. **ステータス・ログ確認**

   ```bash
   # ステータス確認
   sudo systemctl status wild-animals.service

   # ログ確認 (リアルタイム)
   journalctl -u wild-animals.service -f
   ```

## 4. トラブルシューティング

### Q. `PermissionError: [Errno 13] Permission denied: .../server.log` が出る

**原因**: ログファイルの所有権が `root` など、現在のユーザーと異なる場合に発生します（手動で `sudo` を付けて実行した場合など）。

**対策**: 以下のコマンドで、ディレクトリの所有権を現在のユーザーに戻してください。

```bash
# ユーザー名が slab の場合
sudo chown -R slab:slab /home/slab/wild-animals/pi
```

### Q. サーバー等のプロセスが残っていて起動できない

ポート 8000 が既に使用されている場合 (`Address already in use`)、以下のコマンドでプロセスを確認し、停止させてください。

```bash
# ポート8000を使用しているプロセスを確認
sudo lsof -i :8000

# プロセスをkill (PIDを指定)
sudo kill -9 <PID>
```
