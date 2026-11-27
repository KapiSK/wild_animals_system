# KD_edge_cam アナログPIR版

PIC単体で電圧しきい値と範囲外割合を比較する場合は [アナログPIR割合テスト](pic/pir_ratio_test/README.md) を使用する。ESP32へ給電せず、観測窓と採否を出力する独立した試験用ファームウェア。

PIC16LF18313 + Panasonic PaPIRs EKMC2606812Kを使う変更版。旧版のPIC12F629用コードは `../KD_edge_cam/pic/main.c` に保持する。ESP32は [既存のSFTP対応ファームウェア](../KD_edge_cam/esp/camera/camera.ino) を共用する。独立したPICファームウェアと配線・設定仕様をこのフォルダで管理する。

2026-11-27: XC8 v3.10 / PIC16F1xxxx_DFP 1.29.444で既定設定のHEX生成を確認。プログラム253 words / 2048 words、RAM 14 bytes / 256 bytes。実機書き込み、波形、検知性能、消費電流は未確認。

## 各マイコンの機能

| 担当 | 機能 | この版での扱い |
| --- | --- | --- |
| PIC16LF18313（常時給電） | PIRのADC測定、上下しきい値判定、連続サンプル確認、感度設定 | 新規実装。デジタルPIRのエッジ割り込みからWDT周期測定へ変更 |
| PIC16LF18313 | ESP32給電、DONE監視、タイムアウト遮断、撮影後インターバル、状態LED | 旧版の動作方針を移植。DONEは常時入力に変更 |
| XIAO ESP32S3 Plus | OV5640初期化、CDS昼夜判定、照明制御、4枚撮影して初回破棄・3枚保存 | `KD_edge_cam/esp/camera` を共用 |
| XIAO ESP32S3 Plus | SD上の画像・ログ・メタデータ・連番管理 | 共用 |
| XIAO ESP32S3 Plus | Wi-Fi接続、mDNS探索、SFTP転送、未送信データ再送、転送済みデータ整理 | 共用。設定によりFTP/HTTPも選択可 |
| XIAO ESP32S3 Plus | 完了後にGPIO3のDONEをHIGHにしてPICへ通知 | 共用 |

ESP32の2コアを別々のマイコンとは数えない。この構成ではPICが検知・給電、ESP32が撮影・通信を担当する。PIRはマイコンではなくセンサ。Raspberry Piもこの表のマイコンには含めず、画像受信などを担う別ノードとして [KD_pi_server](../KD_pi_server/README.md) を参照する。

ESP32のGPIO5（PIC信号）とGPIO4（電池監視）は既存コードで定義のみ。PICの感度設定をESP32から送る通信、ADC値のログ、可変抵抗による調整、EEPROM設定保存はこの版にはない。感度変更はPICの再ビルド・再書き込みで行う。

## ハードウェアと配線

「LF18313」の対象型番は **PIC16LF18313**。LF品は1.8〜3.6V、PIRは3.0〜5.5Vなので、この設計では両者を常時給電の安定化3.3Vに接続する。PICへ5Vを印加しない。[Microchipデータシート](https://ww1.microchip.com/downloads/en/DeviceDoc/40001799F.pdf) と [対象PIR仕様書](https://industrial.panasonic.com/cdbs/www-data/pdf/EWA0000/ast-ind-370574.pdf) に基づく。

| PIC信号 | 8ピンPDIP/SOICの端子番号 | 接続 |
| --- | --- | --- |
| VDD / VSS | 1 / 8 | 常時3.3V / 共通GND。PIC近傍に0.1µFデカップリング |
| RA0 | 7 | ESP32電源スイッチ。HIGHで給電。ゲート等に外付けプルダウンを設け、リセット中もOFFにする |
| RA1 | 6 | ESP32 GPIO3 DONE。10kΩのGNDへのプルダウンを追加 |
| RA2 / ANA2 | 5 | EKMC2606812K OUT（アナログ入力） |
| RA3 / MCLR / VPP | 4 | 書き込み用。通常は10kΩで3.3Vにプルアップ |
| RA4 | 3 | ESP32 GPIO5。給電中HIGH、ただしESP側では未使用 |
| RA5 | 2 | 状態LED（直列抵抗を付ける） |

PIRはESP32電源スイッチの前から給電し続ける。PIRの端子配列はPICの番号と無関係なので、仕様書の外形図に従ってVDD/GND/OUTを確認する。PIR近傍にも電源デカップリングを設ける。OUTには旧デジタルPIR用の強いプルダウンを残さない。配線容量・出力インピーダンスに対して50µsのADC取得時間が十分か実測する。

旧PIC用HEXは使用不可。ICSPはRA0/RA1を共用するため、書き込み時はESP32と電源スイッチへの影響を避けるよう切り離す。MOSFET単体の向きによってON極性は変わるため、HIGHでONとなる既存電源回路を確認する。DONEは電源遮断後の残留電圧がある間も入力のままにして出力競合を避ける。

## 検知と感度設定

起動後35秒の安定化待ち → WDTスリープ → ADC測定 → 範囲外が連続したらESP32給電 → 3秒の起動待ち → DONEまたは最大180秒待ち → 遮断 → 概算210秒の撮影抑制 → 測定再開。

| 設定 | 既定値 | 意味 |
| --- | --- | --- |
| `PIR_CENTER_MV` | 1100mV | 静止時出力の基準。個体ごとに実測して校正 |
| `PIR_THRESHOLD_MV` | 220mV | 基準からの上下偏差。小さくすると高感度 |
| `PIR_CONFIRM_SAMPLES` | 3 | 連続して範囲外だったサンプル数。大きくすると短いノイズに強くなるが取り逃しも増える |
| `ADC_VDD_MV` | 3300mV | ADC基準である実際の安定化電源電圧 |

判定は `ADC <= 下限` または `ADC >= 上限`。既定の下限は880mV（273 counts）、上限は1320mV（409 counts）。範囲内に戻れば連続回数をゼロにする。正負のどちらの偏差も対象で、連続サンプルの極性は問わない。基準値は固定で、自動追従や起動時の自動校正はしない。

WDTスリープは公称32msで、実際の測定周期には起床・ADC・処理時間が加わる。3回確認の検知遅延はおおむね64〜96msに処理時間とWDT誤差を加えた値。測定間の短いパルスは取り逃す可能性がある。撮影中と抑制期間中は検知しない。持続する異常出力や断線によるレール張り付きも検知条件を満たすため、センサ故障識別は別途必要。

メーカー仕様では静止時のオフセットは1.0〜1.2V、定常ノイズ最大150mV、電源投入後の安定化は最大30秒。±220mVを初期設定とした。±110mVなどの高感度設定はノイズと個体差の影響を確認して選ぶ。これはPIC側の判定条件変更であり、センサのアナログ増幅率や検知距離を直接設定するものではない。[PIR仕様書](https://industrial.panasonic.com/cdbs/www-data/pdf/EWA0000/ast-ind-370574.pdf)

アナログ版は常時ADC変換する構成ではないが、デジタル版より周期的な起床が増える。PIR単体の標準消費電流も170µAであり、ノード全体の低消費電力性能は測定が必要。[製品仕様](https://industrial.panasonic.com/ww/products/pt/papirs/models/EKMC2606812K)

## ビルド

リポジトリのルートで実行する。XC8がPATHにない場合は `-Compiler`、DFPが異なる場合は `-DevicePack` に実在パスを指定する。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File KD_edge_cam_analog/pic/build.ps1
# 高感度側を試す例（実環境での校正が必要）
powershell -NoProfile -ExecutionPolicy Bypass -File KD_edge_cam_analog/pic/build.ps1 -ThresholdMv 110 -CenterMv 1100 -ConfirmSamples 3
```

既定HEX: `.build/pic-analog-220-3-1100-3300/kd_analog.hex`。各設定は [config.h](pic/config.h) に集約。ESP32のビルドは [既存手順](../KD_edge_cam/BUILD.md) を使用する。

## 実機での受入確認

1. 電源投入・PICリセット中のESP電源OFF、35秒間の検知抑制、PIR静止時出力、VDD実測値を確認する。
2. センサを外した試験では電圧源からRA2にGND基準の既知電圧を入力する。1.1Vで非検知、0.8Vと1.4Vの持続で検知、32ms未満のパルスと連続回数不足での動作をオシロスコープで確認する。
3. しきい値110/220/330mVで、同じ移動条件に対する検知率と無人時の誤検知回数を比較する。距離・周囲温度・対象速度・設置角度も記録する。
4. DONEの通常完了、DONEがLOWのままの概算183秒遮断、起動時HIGHの3秒後遮断、遮断後の概算210秒抑制を確認する。WDTの時間には個体・電源・温度による誤差がある。
5. 撮影・SD保存・転送の一連の動作、Wi-Fi不通時の再送、ESP32の電源変動による誤検知、待機平均電流を確認する。

これらは未実施の試験手順であり、コンパイル成功を実機動作保証として扱わない。
