# 1 MHz HaLow 再実験：共通silex親機・子機2構成

[使用機材・配線・3構成の比較実験の概要](実験概要.md)

[FTPで300 KBのJPEGを3枚送る手順](FTP_ja.md)

| コード | 送信側から受信側まで |
| --- | --- |
| `s` | 送信Pi → Ethernet → silex子機 → HaLow 1 MHz → silex親機 → Ethernet → 受信Pi |
| `b` | 送信Pi＋BeatCraft子機 → HaLow 1 MHz → 同じsilex親機 → Ethernet → 受信Pi |

親機側は固定し、子機側の機器構成を比較する。同じ地点で2.4 GHz（XIAO ESP32-S3＋Aterm）も測る場合は[ESP実験手順](ESP24_ja.md)を参照する。

## 送信PiのRSSI取得プログラムを更新する

研究室PCのVS Codeターミナルで、`test2` から `python halow_experiment/deploy_pi.py --br` を実行する。既にSSHホスト鍵を確認済みの `slab@172.21.176.128`（halow-s）に接続し、`~/halow_experiment/field_v2/` の `br_radio.py` と `field.py` を更新する。変更前のファイルはPiの `~/halow_backup_*` に保存する。転送後にファイルの一致を検証し、実機のRSSIを3回読む。設定や実験結果は変更しない。プログラムに変更がない限り、毎回の配置は不要。

## 研究室での再測定（300 KB × 3枚）

研究室PCの `halow_experiment` で `python indoor_check.py` を実行。es-test、halow-s、ec-testの順にSSH認証する。3台ともPC時刻との差を確認する。BeatCraftの時計が2秒超、7日未満遅れているときはsudoで補正を試みる。差が2秒を超えたままなら測定しない。手動でPiから直接 `field.py` を使う場合は、先にPCで `python beat_check.py` を実行して時計とRSSIを確認する。測定中の時計変更は避ける。

室内約1 mで各構成を順に1回ずつ測る。PCへの回収先は `results/bench_日時_300KB/`。同じ3枚を両送信Piの `corpus_300KB/` にも残す。別内容の既存ファイルがある場合は上書きしない。システム時計の自動同期や無線機の設定は別途確認する。

画像はKD6イベント0011の実写3連写を1280×720のまま再圧縮し、JPEGコメント領域で各300,000バイトに調整した。1イベント900,000バイト。旧条件は python indoor_check.py --kb 200 で実行する。day、night、vegetationはプログラム互換の識別名で、撮影条件の分類には使わない。原本との対応は `corpus/source_200KB.csv` に記録。

## 固定条件と配置

silex親機とBRは1 MHz・Duty Window 1秒、アグリゲーションON、転送レートAUTO、帯域制限ONを機器画面で確認する。親機のチャネルは実験中同じ値に固定し、チャネル番号や設置条件をnotesに残す。BeatCraftのDuty制御は既存設定を維持し、分かる場合のみ値を記録する。YAMLに書く帯域幅・Dutyは実験の指定条件で、実機の読み出しや変更は行わない。

| 機器 | 接続先 | 室内の測定用IP例 |
|---|---|---|
| halow-s | eth0 → BR | 192.168.50.20 |
| ec-test | wlan0 → BeatCraft | 192.168.50.3 |
| es-test | eth0 → 共通親機 | 192.168.50.10 |
| ESP受信専用Pi | eth0 → Aterm | 192.168.8.10（要確認） |

各送信Piに同じJPEGを配置する。実験の前に両送信PiとESP用SDで画像が同じことを確認する。

## 室内の事前準備

1. リポジトリの `halow_experiment/` 全体（既存ソースと `field_v2/`）を両Piに用意。両Piで `cd halow_experiment`。Python 3.9以上（古いPythonでは対応する依存パッケージを確認）、`iproute2`、iperf3（`--get-server-output` 対応）、送信側に `ping` を用意。無線情報を確認する場合は `iw`、有線の確認には `ethtool` があると便利。
2. `python3 -m venv .venv` と `.venv/bin/python -m pip install -r requirements.txt` を研究室で済ませる。現地ではダウンロード不要。
3. 両Piで `.venv/bin/python field_v2/field.py doctor`。測定用の送信元IP、受信PiのIP、送受信IF名を実機で確認。`profiles.yaml` または室内でのIPを記入した `profiles.lab.yaml` を `profiles.local.yaml` としてコピーし、実機の値と照合する。両Piで同じ設定を使う。下のコマンドは `field_v2/profiles.local.yaml` に保存した場合の例（作業ツリーに追加・コミットしない）。
4. 送信Piの `corpus_300KB/` に `day.jpg`・`night.jpg`・`vegetation.jpg` と `manifest.csv` が揃っていることを確認する。両送信Piで直接 field.py を使う場合は config.yaml の sender.manifest を corpus_300KB/manifest.csv に設定する。既存ファイルは照合し、異なる場合は別実験のデータとして退避する。
5. silexの親機・子機またはBeatCraftの組み合わせを1 MHzで先に接続する。管理用LANと測定LANを区別し、親機管理IPではなく受信Piのアドレスを使う。下記は `s` の例。機器構成を切り替えたら `b` に読み替え、前の受信プロセスは停止してから該当プロファイルで起動する。

受信Pi：
```bash
.venv/bin/python field_v2/field.py --profiles field_v2/profiles.local.yaml rx s
```

送信Pi：
```bash
.venv/bin/python field_v2/field.py --profiles field_v2/profiles.local.yaml plan s 10
.venv/bin/python field_v2/field.py --profiles field_v2/profiles.local.yaml bench s 1
```

手動のiperf3試験ですでに受信Piの5201番が使われている場合は、`sudo ss -ltnp | grep 5201` で同じ測定IPでのiperf3待受を確認する。確認済みなら `rx s --existing-iperf` または `rx b --existing-iperf` と指定する。画像用HTTPだけを立ち上げ、既存のiperf3は停止しない。

通常の `rx` は測定用IPに限ってローカル実験用HTTP（8080）とiperf3（5201）を待ち受ける。信頼できる分離ネットワーク内で、必要な時間だけ起動。停止は Ctrl+C。 `plan` は設定と試行数を表示するだけで無線通信を行わない。 `bench` はping 30回、iperf3 60秒×1回、JPEG 3枚の1イベントを実行。結果は経路・到達性・TCP受信側の値・3枚の照合とACKを分けて確認。

## 現地実験

```bash
.venv/bin/python field_v2/field.py --profiles field_v2/profiles.local.yaml pilot s 10
.venv/bin/python field_v2/field.py --profiles field_v2/profiles.local.yaml field s 300
```

`pilot` と `field` はping 30回、TCP 60秒×3回（送信Pi→受信Pi）を実施。全地点でpilotは3イベント、fieldは10イベント（各3枚）。距離上限は1,000 m。経路不一致では送信を中止する。pingが全損でも経路が有効ならTCP・画像送信を試みる。限界位置で補足計測する場合は `edge s 250` などで画像1イベント・180秒期限だけを別記録する。通常の画像イベント期限は120秒。両構成で同じ位置、アンテナ高さ、試行条件、比較する画像セットを維持する。

子機側のRSSI（親機→子機）は、silexでは送信PiからBR-100AHの公開画面 `http://192.168.50.2/ssi/public/stat/sysst_main.htm` の Wireless Signal Strength を、BeatCraftではiwのsignalを読む。TCP測定中は約1秒ごとに取得し、`radio_tcp.jsonl` に記録する。取得間隔と機器内部の更新間隔は異なる場合がある。取得不能は欠測とし、0として集計しない。親機側の手動値（子機→親機）は別に記録する。室内実験では `indoor_check.py` が実行時に更新版の `field.py` と `br_radio.py` を送信Piの実験フォルダへ転送する。

## ログの保存・集計

成果物は `results/field_v2/` の下に置かれる。送信Piは `logs/`、受信Piは `received/`。受信データと検証用のスナップショットは途中を省略せずコピーする。送信ログのあるPi（または同じプロジェクト構造の集計用コピー）で：

```bash
.venv/bin/python field_v2/field.py report --received /path/to/received_snapshot
```

`--received` を省略すると受信ファイルの検証数は空欄になる。期限内ACK、受信済み3枚、受信済みだがACKなし、未試行を別々に扱う。タイムアウトだけで画像喪失とは断定しない。TCPは正常な受信側結果の全値と中央値を出力し、失敗や欠測を0に置き換えない。

## 3構成をまとめて集計

1. 送信Pi 2台の `results/field_v2/logs/` の中身を、各地点フォルダごと集計PCの同じ場所へコピーする。ESPのSDの `esp24.csv` は `results/esp24/esp24.csv` にコピーする。受信Piの画像は構成ごとに別の保存先を使う。
2. 下の最初のコマンドを実行する。集計CSVと同名のフォルダに出る `ap_rssi_template.csv` を `ap.csv` として作業フォルダにコピーする。親機の接続ステーション一覧で各送信機のMACを確認し、実測中に控えたUTC時刻とRSSI（例 -68）を記入する。同一地点で複数回読んだら同じpointの行を追加する。欠測は空欄。
3. 2番目のコマンドで再集計する。使わないオプションは省略できる。`--received` はHaLowの受信画像一式だけに使う。

```bash
python field_v2/field.py report --esp results/esp24/esp24.csv
python field_v2/field.py report --esp results/esp24/esp24.csv --ap-rssi ap.csv --received /path/to/received_snapshot
```

集計フォルダにはRSSI、TCP受信速度、ping損失率、画像3枚の期限内ACK成功率、成功イベントのACK時間のPNGを出力する。モード別に1実行を1点とし、現行60秒版の終了した測定を対象とする。旧10秒版、経路異常、中断などの行もCSVには残る。同じモードで異なる場所や設定を混ぜないよう、別実験のログはフォルダとSDログを分けて管理する。

- pingの最小・平均・最大・標準偏差はms。無応答では応答時間は空欄。TCPは有効な受信側結果の中央値（Mbps）。ESPは専用TCP、HaLowはiperf3。
- RSSIは親機の手動値、silex・BeatCraftそれぞれのTCP測定中の子機側中央値（`station_rssi_median_dbm`、有効件数は `station_rssi_n`）、ESPの測定前10回の中央値を分けて扱う。測定方向・タイミングは異なる。
- ack_pctは期限内に完了応答を受けたイベント数÷記録したイベント数×100。HaLowの送信前の経路・準備エラーは除外する。中断した記録はunfinishedも確認する。画像を全く試していない地点は空欄。ESPの保存状況は[ESP手順書](ESP24_ja.md)を参照する。

## テスト

```bash
.venv/bin/python -m unittest discover -s field_v2 -v
```

経路とIFは模擬し、JPEGはループバックの実HTTPで照合する。Pi実機での経路・無線・iperf3の動作は別途室内で確認する。
