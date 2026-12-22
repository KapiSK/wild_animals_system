# HaLow・ESPのFTP画像転送

PCと各Piの作業ディレクトリは `halow_experiment`。1イベントで300,000バイトのJPEGを3枚送る。受信Piは各画像のバイト数とSHA-256を検証し、照合済みの画像を端末ID・イベントIDごとに保存する。送信側は各STORの完了後にSIZEを問い合わせ、3枚目の照合済みサイズを期限内に受け取ると成功を記録する。通常は120秒、edgeは180秒。集計CSVの `image_protocol` に方式が入る。

| 受信Pi | 制御接続 | パッシブデータ接続の設定範囲 | 速度測定 |
|---|---|---|---|
| es-test | 192.168.50.10 TCP 2121 | TCP 50000～50009 | iperf3 5201 |
| wifi24-rx | 192.168.8.10 TCP 2121 | TCP 50000～50009 | TCP 5202 |

平文FTPを使うため、専用の実験LANで運用する。FTPユーザーは `field`。各Piは `~/.config/halow_experiment/ftp_password` を読む。PCでの再配置は `python deploy_ftp.py`。PCの `.ftp-local/` にある2系統の専用パスワードは再配置時にも使う。ログに含めない。

## 室内でHaLowを一括測定する

PCから次を実行する。受信待機の開始と終了、silexとBeatCraftの順次測定、ログ回収を自動で行う。手動起動した画像受信サーバーがある場合は先に終了する。

```powershell
python indoor_check.py --ftp
```

## 現地でHaLowを測定する

es-testで受信待機を開始する。5201番で既存のiperf3が待ち受けている場合の例。空いている場合は末尾の `--existing-iperf` を外す。送信側の切り替え中もこのプロセスを動かしておく。停止はCtrl+C。

```bash
python3 field_v2/field.py --profiles field_v2/profiles.lab.yaml rx s --ftp --existing-iperf
```

halow-sとec-testで、それぞれ対応する行を順番に実行する。室内1 mの例。現地では `bench s 1` を `field s 100` など実際のモード・構成・距離に合わせる。保存先はes-testの `results/field_v2/received/`。

```bash
# halow-s
python3 field_v2/field.py --profiles field_v2/profiles.lab.yaml bench s 1 --ftp
# ec-test
./field-python field_v2/field.py --profiles field_v2/profiles.lab.yaml bench b 1 --ftp
```

## ESPを測定する

1. [ESPの準備手順](ESP24_ja.md)に従い、更新した `esp24/esp24.ino` と同じフォルダに `ftp_upload.h` がある状態でスケッチを書き込む。
2. microSD直下に `corpus_300KB/` のJPEG 3枚と `images.json` を置く。既存の `wifi.json` に `ftp_password` を追加する。この値はPCの `.ftp-local/esp_password` の中身を使う。接続先は `192.168.8.10`。下記は記入例。

```json
{"ssid":"Atermの2.4GHz用SSID","password":"Wi-Fiのパスワード","receiver":"192.168.8.10","ftp_password":"esp_passwordファイルの内容"}
```

3. wifi24-rxで受信待機を開始する。受信先は `results/esp24/received/`。

```bash
./field-python field_v2/esp_receiver.py --rx 192.168.8.10 --ftp
```

4. シリアルモニターを115200 bpsで開き、起動時の `Images: FTP` を確認する。`bench 1` を送信し、SDの `esp24.csv` の `image_ms,ack` と受信Piの `receiver.jsonl` のイベントIDを照合する。

HTTPで再測定するときはPiとPCの起動引数から `--ftp` を外し、ESPの `wifi.json` から `ftp_password` を外して再起動する。
