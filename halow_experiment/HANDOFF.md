# ノートPC側のCodexへ｜HaLow・ESP現地実験

## 最初の依頼

送信Pi 2台を実験用ノートPCに接続済み。まず実際の配線、Windowsのネットワーク、各Piの管理IPを確認し、研究室Wi-Fiとインターネットを切った状態でも操作できるようにする。作業中のCodexにはオンライン接続が必要なので、切断テストの前にローカル操作手順を用意する。現地では受信拠点を固定し、1人でPCと送信機を移動する。

解凍先のこのファイルがあるディレクトリが作業ルート。まず [現地手順](offline/README.md) と [FTP手順](field_v2/FTP_ja.md) を読む。測定操作には Windows x64 の `offline/FieldTest.exe` を使う。研究室用の固定接続先を使う indoor_check.py は現地用パッケージの対象外。

## 1. ノートPCで確認する

PowerShellで次を実行し、Ethernetアダプター数、リンク状態、IP、経路を確認。前のPCで見えていたCOM番号や研究室IPは引き継げない。SSHユーザーは全Piで `slab`。パスワードは本人が端末で入力する。

```powershell
Get-NetAdapter | Format-Table Name,InterfaceDescription,Status,LinkSpeed,ifIndex
Get-NetIPConfiguration
Get-NetRoute -AddressFamily IPv4 | Format-Table InterfaceAlias,DestinationPrefix,NextHop,RouteMetric
Get-NetNeighbor -AddressFamily IPv4 | Format-Table InterfaceAlias,IPAddress,LinkLayerAddress,State
Get-Command ssh.exe
[System.IO.Ports.SerialPort]::GetPortNames()
ping.exe -4 -n 2 halow-s.local
ping.exe -4 -n 2 ec-test.local
.\offline\FieldTest.exe --preview
```

名前解決に成功したら、管理用アダプターを通るかを確認。各Piに接続し、`hostname`、`ip -br link`、`ip -br -4 addr`、`ip route`、`date -Is` を実行。halow-sはNetworkManager、ec-testは前回NetworkManager停止。実際に有効なネットワーク管理方式とUSB-LANのIF名を確認する。

| 機器 | PCから操作する管理経路 | 実験用の経路 |
|---|---|---|
| halow-s（s） | USB-LANを想定。接続方法とIF名は現物確認 | eth0 192.168.50.20 → BR-100AH 192.168.50.2 |
| ec-test（b） | 内蔵eth0。以前のリンクローカルIPは169.254.160.79 | wlan0 192.168.50.3 → BeatCraft HAT |
| es-test | 受信拠点で起動 | eth0 192.168.50.10、silex親機 192.168.50.1 |
| wifi24-rx | 受信拠点で起動 | eth0 192.168.8.10、AtermのLAN |
| ESP32-S3 Sense | USBシリアル115200 bps | Atermの2.4 GHz専用SSID |

管理IPは未確定。ハブで3台をつなぐ場合の例はPC 192.168.77.10/24、halow-s 192.168.77.20/24、ec-test 192.168.77.30/24。PCのLANポート2本で各Piに直結する場合は別々のサブネットを使う。例はPC 192.168.77.10 ↔ halow-s 192.168.77.20、PC 192.168.78.10 ↔ ec-test 192.168.78.30（各/24）。既存経路と重複しないことを確認し、管理LANのゲートウェイとDNSは空欄。SSH接続中にその接続経路を失わないよう、変更前に復旧方法を用意する。

## 2. 前のPCで確認済みのこと

- 4台の `~/halow_experiment` にFTP対応版を配置済み。両受信Piはローカルの一時ポートで起動確認済み。送信Piは300,000バイト×3枚を確認済み。既存のFTP認証ファイルは各Piの `~/.config/halow_experiment/ftp_password`。不用意に再生成しない。
- FieldTest.exeは3構成のプレビューを確認済み。1構成ずつ指定し、HaLowはSSH、ESPはUSBで測定を開始。PCへの一括ログ回収機能はない。FieldTest.csから再ビルドする場合はWindowsの.NET Framework csc.exeに `/codepage:65001 /platform:x64` を指定。
- 以前の室内約1 m・1 MHz想定での300 KB×3枚の実測はHTTP。silex 38.89秒、BeatCraft 33.78秒、各1試行。FTPはPC内の送受信と破損拒否を確認済み。実回線でのFTP試験はこれから。
- ESPスケッチはXIAO_ESP32S3、esp32コア3.3.11、ArduinoJson 7.4.2でコンパイル済み。前回の許可範囲はPi 4台の配置まで。ESPへの書き込みは未実施。USBの対象を特定し、書き込み前に本人に確認する。
- このZIPにパスワードやwifi.json、SSH鍵は含めていない。ESP用FTPパスワードは前のPCの `halow_experiment/.ftp-local/esp_password` とwifi24-rxの上記認証ファイルにある。本人がローカルでSDのwifi.jsonに設定し、チャットやログに値を出さない。

## 3. 現地へ持ち出す前の確認

1. SSH鍵認証と受信Piのsystemd自動起動は未設定。まず [受信待機手順](offline/README.md) で両受信Piを起動。HaLowはTCP 2121と5201、ESPは2121と5202を確認する。受信PiへのSSHを閉じて待機を確認。
2. 送信Piで `ip route get 192.168.50.10 from 192.168.50.20`（s）、`ip route get 192.168.50.10 from 192.168.50.3`（b）を実行し、それぞれeth0、wlan0を確認。BeatCraftの時計ずれに注意。FieldTest.exeは時刻を補正しない。
3. 室内約1 mで `s → bench → 1 → 管理IP`、次にbを実行。ESPはFTP設定と書き込み後にespを選ぶ。実機の帯域幅、Duty、距離は人が確認。設定値は [profiles.lab.yaml](field_v2/profiles.lab.yaml) を参照。
4. ping 30回、TCP 60秒、RSSI、画像3枚の期限内ACK、受信ファイルのサイズとSHA-256を確認。JPEGは1枚300,000バイト、1イベント900,000バイト、通常期限120秒。終了表示だけで成功と判定しない。ログは各端末に残る。回収先と現地で未確認の項目を報告する。

詳細は [実験概要](field_v2/実験概要.md) と [ESPのSD準備](field_v2/ESP24_ja.md) を参照。
