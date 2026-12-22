# 同じ地点でHaLowとESPの2.4 GHzを測る

FTPを使う場合は[FTPのSD設定と受信コマンド](FTP_ja.md)を参照する。

XIAO ESP32-S3 Sense＋microSDとAtermの2.4 GHz専用SSIDを想定する。カメラ撮影は行わず、送信Piと同じ固定JPEGを使う。既存のカメラ用スケッチは別に保管し、実験用ボードに書き込む。書き込むとボード上のプログラムは置き換わる。

## 配線と配置

- 送信地点にHaLow送信PiとESPを置く。ESPのUSBを送信PiまたはPCに接続してシリアル操作する。
- 受信地点ではHaLow受信Pi（es-test）をsilex親機へ、ESP受信専用Pi（wifi24-rx）をAtermのLANポートへ接続する。受信Piの固定IPは192.168.8.10。受信Piで `ip -br -4 addr` を確認する。Aterm側で無線端末から有線端末に到達できるようにする。
- 両Piに更新後の `halow_experiment/` 全体を置き、[既存手順](README_ja.md)の環境を使う。以下は同フォルダで仮想環境を有効にした状態で実行する。ESP受信プログラムに認証はない。分離した実験LAN内で使用し、終了時にCtrl+Cで停止する。

## 300 KB × 3枚の準備

PCの corpus_300KB/ にあるJPEG 3枚と images.json をセットでmicroSD直下にコピーし、下記の wifi.json を用意する。画像を再登録する場合は次の手順を使う。

```bash
python prepare_corpus.py corpus_300KB
python field_v2/esp_receiver.py --prepare corpus_300KB
```

microSDの直下に以下の5ファイルを置く。画像を変更したら2コマンドを再実行し、画像とimages.jsonをセットで更新する。

- `corpus_300KB/` から `day.jpg`、`night.jpg`、`vegetation.jpg`
- `results/esp24/images.json`（サイズとSHA-256）
- `wifi.json`（自分で作成。下は例。パスワードはSDに平文で入るため、リポジトリや回収ログには含めない）

```json
{"ssid":"Atermの2.4GHz用SSID","password":"実際のパスワード","receiver":"192.168.8.10"}
```

## ESPに書き込む

Arduino IDEで [esp24.ino](esp24/esp24.ino) を開く。ボードはXIAO_ESP32S3、esp32 by Espressif Systems 3.3.11、ArduinoJson 7.4.2を想定。USB CDC On BootをEnabledにする。SDのSCK/MISO/MOSI/CSは7/8/9/21。GPIO44でSD電源を制御する既存KD基板の場合のみ、冒頭に `#define KD_SD_POWER` を追加する。SDを挿して起動し、シリアルモニタを115200 bps・改行ありにする。Readyが見えなければモニタを開いた状態でリセットする。

## 受信Piで起動

ESP受信Piで1つ目、HaLow受信Piで2つ目を起動する。IPは例。ESP側はTCP 5202とHTTP 8081、HaLow側はiperf3 5201とHTTP 8080を使う。

```bash
python field_v2/esp_receiver.py --rx 192.168.8.10
```

```bash
python field_v2/field.py --profiles field_v2/profiles.local.yaml rx s
```

## 送信地点での操作

室内で先に `bench 1` から試す。各地点で1構成ずつ実行する。例として10 m本実験なら、送信Piで次を実行する。

```bash
python field_v2/field.py --profiles field_v2/profiles.local.yaml field s 10
```

終了したらESPのシリアルモニタへ `field 10` と入力し、finishedまで待つ。BeatCraftも測るときは両PiのHaLow設定をbに切り替えて再測定する。アンテナ位置・高さ・向きを揃え、順番、時刻、距離、SSID、BSSID、チャネルを記録する。反復では測定順を入れ替える。

| ESP入力例 | RSSI | TCP | 画像イベント |
|---|---|---|---|
| bench 1 | 10回 | 60秒×1 | 1 |
| pilot 10 | 10回 | 60秒×3 | 3 |
| field 10 / field 300 | 10回 | 60秒×3 | 10 |
| field 100 など他の地点 | 10回 | 60秒×3 | 10 |
| edge 250 | 10回 | なし | 1 |

距離は1～1000 mの整数。edge以外ではRSSI測定後に受信PiまでICMP pingを30回実行する。旧版のESPと受信プログラムの両方を更新すること。画像は3枚で1イベント。ESPは通常120秒、edgeは180秒以内の完了応答を成功とする。ブロッキング通信のため期限超過後に処理が戻る場合がある。pingの各応答時間（ミリ秒）と送受信数も記録する。

## 回収と判定

SDのesp24.csvをコピーした後、以下を実行すると地点別の集計CSVが `results/esp24/` に出る。パスは回収先に合わせる。未完了の試行はunfinished列に数える。集計はSD側の応答記録を使い、受信ファイルの照合は別途行う。

```bash
python field_v2/esp_receiver.py --report results/esp24/esp24.csv
```

- SDの `esp24.csv` は追記式。idに端末、モード、距離、ランダム識別子、試行番号が入る。uptime_msは起動後の時間。接続できない場合はno_link。rssi行のesp_rssi_dbmを集計し、空欄は欠測。HaLow親機のRSSIとは測定方向が異なる。
- tcp_Mbpsのok行のvalueはPi受信側の実効Mbps。受信Piの `results/esp24/tcp.jsonl` に受信バイト数と受信時間を保存する。60秒送信し、最初と最後のデータを受信した時刻の差を使う。59.75秒未満は無効。HaLowのiperf3とは測定実装が異なるため、構成名と測定方法を併記する。
- image_msのvalueは経過ms。startの異なるID数を分母、ack数を分子にする。startだけの試行は中断として確認する。failedでも受信済みの可能性がある。受信Piの `results/esp24/received/` を丸ごと保存し、receiver.jsonlのcycle_idとSDのidを突き合わせる。finishedは手順終了を示し、全試行成功を保証しない。
- `python field_v2/field.py report --esp results/esp24/esp24.csv` でHaLowとの共通CSVとグラフを作る。比較は同じ距離・同じ画像・同じモードで行う。端末やアンテナも異なるため各システムの性能として扱う。
