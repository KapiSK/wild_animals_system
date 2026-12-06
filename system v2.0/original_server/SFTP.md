# エッジからのSFTP受信

構築・鍵・設定・動作確認は [SFTP運用手順](../../deploy/SFTP_DEPLOYMENT.md) を参照してください。
このフォルダの `setup_sftp_inbox.sh` で既存クラウドAPI用の受信サービスを登録できます。
`setup_cloud_services.sh` は新規API構築時に、`.env.transfer` があればimporterも登録します。

既存本番のディレクトリ移行は [PRODUCTION_MIGRATION.md](PRODUCTION_MIGRATION.md) を使用します。
画像・DB・`.env` が旧ディレクトリに残る構成では、その設定ファイルとvenvを指定してください。
受信対象はエッジの画像・稼働通知、およびsatosの抽出JPEG・元MOV動画・カメラ状態情報です。
動画受領には同フォルダの `video_receipts.py` も必要です。
