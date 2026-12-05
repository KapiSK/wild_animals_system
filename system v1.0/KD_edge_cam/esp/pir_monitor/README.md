# PaPIRs / PIC 波形モニター（XIAO ESP32S3）

PCとXIAOをUSB接続し、Arduino IDEのシリアルプロッタでデジタル波形、シリアルモニタでパルス時間・HIGH割合を見る専用スケッチ。
XIAO ESP32S3 / Plusに対応するピン割り当て。追加ライブラリは不要。

## 配線

![配線図](wiring.svg)

| 測る信号 | 接続先（XIAOの基板表記） | ESP32 GPIO | 接続元 |
| --- | --- | --- | --- |
| PIR出力 | D0 / A0 | GPIO1 | PaPIRs OUTとPIC GP2（物理5番）の接続点 |
| PIC観測マーカー | D1 / A1 | GPIO2 | PIC GP4（物理3番） |
| PIC結果LED信号 | D3 / A3 | GPIO4 | PIC GP5（物理2番）、LED抵抗のPIC側 |
| 共通GND | GND | — | PIC VSS（物理8番）、PaPIRs GND |
| PC | USB-C | — | データ通信対応USBケーブル |

```text
PaPIRs OUT ──────┬──── PIC GP2（5番）
                └──── XIAO D0 / GPIO1

PIC GP4（3番）───┬──── XIAO D1 / GPIO2
                └──── 抵抗 ── 観測LED ── GND（既存、任意）

PIC GP5（2番）───┬──── XIAO D3 / GPIO4
                └──── 抵抗 ── 結果LED ── GND（既存）

PaPIRs GND ────────── PIC VSS（8番）── XIAO GND
既存3.3V電源 ──────── PIC VDD（1番）・PaPIRs VDD
PC USB ────────────── XIAO USB-C（電源＋通信）
```

- すべて3.3V信号を前提とする。XIAOはUSB給電、PIC・PaPIRsは現在の3.3V電源を使い、**GNDを共通接続**する。既存電源の3.3VとXIAOの3V3端子を並列接続しない。
- XIAOの入力はすべて`INPUT`。既存信号を駆動せず、内部プルアップ・プルダウンも追加しない。
- PICのGP4/GP5はLEDのカソード側ではなく、GPIO端子側から分岐する。信号観測だけなら追加LED・抵抗は不要。
- GP4/GP5を観測しない場合は対応するXIAO入力をGNDへ接続し、浮かせない。PaPIRsを外す試験ではD0とPIC GP2も適切にLOW固定する。PaPIRs接続時の負荷抵抗は型番仕様に従う。
- PaPIRsの端子順は型番未確定のため図示していない。OUT/VDD/GNDの印字・資料を確認する。
- このXIAOにはカメラ・照明・SDの配線を接続せず測定に使用する。既存カメラ用配線がある場合はD0/D1/D3との競合を解消する。

## Arduino IDE

1. `pir_monitor.ino` を開く。
2. ボードを **XIAO_ESP32S3**、PCにつながるポートを選択する。
3. **USB CDC On Boot: Enabled**、USB Modeは **Hardware CDC and JTAG** を選ぶ。PSRAMはこのスケッチでは不要。
4. 検証して書き込む。必要ならリセットしてUSBポートを選び直す。
5. シリアルプロッタ、またはシリアルモニタを **115200 baud** で開く。同じポートを両方で同時に開かない。

ESP32コア付属のGPIO・タイマー機能のみ使用する。起動時はプロッタ用出力で、接続を待たずに測定を開始する。
PC側表示を開いた後にPICを起動すると、起動表示・安定化待ちから観測できる。

## シリアルプロッタ（既定）

約10ms間隔でラベル付き数値を出力する。重なりを避けるため、各信号を縦方向にずらして表示する。

| トレース | LOW | HIGH | 意味 |
| --- | --- | --- | --- |
| PIR | 0 | 1 | 出力直前に保持しているPIR状態 |
| WINDOW | 2 | 3 | PICのGP4。既存テスト版では観測中約3秒HIGH |
| RESULT | 4 | 5 | PICのGP5。採用時約1秒HIGH、他に起動・不採用表示も含む |
| PIR_seen | 6 | 7 | 前回表示から今回表示までにPIRのHIGHが一度でもあったか |
| Zero / Top | 0 | 7 | 表示スケール固定用の基準線 |

10ms表示では1msパルスがPIR線に見えない場合があるため、`PIR_seen`で短いパルスの発生を補助表示する。
`PIR_seen`の横幅は実際のパルス幅ではない。正確な時間の確認には詳細モードを使う。
横軸は出力データの順番で、USBが詰まると10ms間隔を維持できない。表示が停止しても保存済みの過去波形を再生する機能はない。

## シリアルモニタ（詳細）

モニタの送信欄に **`t`** を入力して送信する。改行設定は任意。
**`p`** を送るとプロッタ用出力へ戻る（モニタを閉じてプロッタを開く）。リセットでも既定モードへ戻る。

```text
EDGE t_ms=40123.500 ended=HIGH duration_ms=1.500 complete=1
WINDOW_START t_ms=42000.000
WINDOW_END t_ms=45000.120 window_ms=3000.120 high_ms=901.000 high_pct=30.03
RESULT_LED t_ms=45001.000 level=1
SUMMARY span_ms=3000.2 high_pct=30.03 rises=12 state=LOW age_ms=30.0 dropped=0 windows=1 last_window_pct=30.03
```

上は形式例であり、実機の測定結果ではない。

- `EDGE`：PIRが変化した時刻、終了したレベル、その継続時間。`complete=0`はESP起動前から続く最初の区間で、実際の全長ではない。
- `WINDOW_END`：**PIC GP4がHIGHだった区間そのもの**の長さ、PIRのHIGH累積時間・割合。ESP起動時にGP4が既にHIGHなら、その窓は`incomplete_start=1`として除外する。
- `RESULT_LED`：PICの結果LED信号の変化。起動表示や不採用点滅も含むので、HIGHになっただけで「採用」と断定しない。
- `SUMMARY`：約3秒ごとの統計。`span_ms`が実際の集計期間、`rises`がPIR立ち上がり回数。`state`と`age_ms`は現在の状態とその継続時間。
- `last_window_pct`：最後に完了したPIC観測窓の割合。窓未取得なら-1。`windows`で新しい観測結果か判断する。
- `dropped`：詳細ログのリングバッファが満杯になり捨てたレコードの累計。0以外なら詳細ログは不完全。時刻積算はログ出力とは独立して継続する。

割合は割り込みで取得したエッジ間時間を積算して求める。PIC側は500µs間隔の標本数で割合を求めるため、しきい値近辺で両者が完全一致するとは限らない。
割り込み遅延や、割り込み処理前に複数回変化するような非常に短いパルスは測定誤差・見逃しになり得る。`dropped=0`は入力エッジの取り逃がしゼロを保証しない。
Wi-Fi/BLE・カメラ・SDは初期化しない。USB切断中も測定は続くが、詳細ログを無期限には保存しない。

## 最初の確認

Arduino ESP32コア3.2.0の `esp32:esp32:XIAO_ESP32S3` でコンパイル確認。実機への書き込み・波形精度の測定は未実施。

1. PIC観測マーカーと結果LEDがプロッタのWINDOW/RESULTと一致することを確認する。
2. 詳細モードで`window_ms`が約3000、`dropped=0`であることを確認する。
3. 人が動いているとき／離れて静止しているときで`high_pct`、HIGH/LOW継続時間を比較する。
4. 採用を繰り返す場合は、PIC結果表示の後に短いLOWと新しいHIGHが出ているか確認する。
5. 観測LEDを外した場合も同じ測定を行い、LED負荷の影響を比較する。

これはデジタル時間測定器。電源の揺れや入力電圧の立ち上がり形状はオシロスコープで確認する。

参考：[SeeedのXIAOピン表](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/)、[Arduino IDEシリアルプロッタ](https://docs.arduino.cc/software/ide-v2/tutorials/ide-v2-serial-plotter/)。
