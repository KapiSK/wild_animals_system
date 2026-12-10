# カメラのビルド検証

対象：`esp/camera/camera.ino`（既定FTP）。本番用のアカウント設定は [カメラFTP運用手順](../KD_pi_server/CAMERA_FTP.md) を参照。以下のSFTP検証記録はモード2のものです。
使用機材：XIAO ESP32S3 Plus、直接配線のOV5640、SDカード。
撮影・SD保存はユーザー環境で動作確認済み。既存GPIO割り当てを維持する。
実機への書き込みはユーザーがArduino IDEで行う。CLIはコンパイル検証専用。

## Arduino IDEでの準備

1. `esp/camera/camera.ino` を開く。
2. ライブラリマネージャーでArduinoJson 7.0.4を用意する。SFTPを選ぶ場合はLibSSH-ESP32 5.9.0も用意する。下記CLI用の `.build/arduino` はIDEのライブラリ保存先とは別。
3. PSRAMを `OPI PSRAM` に設定する。
4. 既に撮影・SD保存が動いている基板・Flashサイズ・パーティション設定を控え、下記の検証条件と比較する。CLIの8MB設定をPlusの推奨設定としてそのまま転記しない。
5. `transfer_secrets.h` を設定し、IDEの「検証」でコンパイルしてから書き込む。SFTP接続にはSDカード上の秘密鍵も必要。

## 検証環境

- Arduino CLI 1.3.0
- Espressif Arduino ESP32 core 3.2.0
- ArduinoJson 7.0.4
- LibSSH-ESP32 5.9.0
- FQBN：`esp32:esp32:XIAO_ESP32S3:PSRAM=opi`

2026-11-06：上記条件でSFTP版のコンパイル・リンク成功。
プログラム領域 1,338,758 / 3,342,336 bytes（40%）、静的RAM 69,792 / 327,680 bytes（21%）。
これは静的なビルド結果で、SSH接続時のヒープ・スタック使用量や実機動作の保証ではない。
ビルドログ：`.build/camera-sftp.log`。この検証のためのファームウェアソース変更は不要だった。

PowerShellでリポジトリ直下から実行する。

```powershell
# 初回：検証用ライブラリの取得とコンパイル
./KD_edge_cam/build_camera.ps1 -InstallLibraries
# 2回目以降
./KD_edge_cam/build_camera.ps1
```

ESP32コアは既存のArduino環境から使用する。再現時は3.2.0を用意する。
ライブラリは `.build/arduino`、生成物は `.build/camera-sftp` に配置する。
このスクリプトは書き込みを行わない。

## 実機確認との区別

コア3.2.0のXIAO定義ではFlashサイズが8MBのみで、PSRAMは既定で無効。
今回のコンパイルではOPI PSRAMを明示的に有効にし、Flash設定は8MBのまま使用する。
Plusの16MBを使うパーティション構成は未検証。実機へ書き込む前に、現在動作しているArduino IDEの基板・Flash・PSRAM・パーティション設定を照合する。

[Seeed公式資料](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/)ではPlusは16MB Flash / 8MB PSRAM。
またSense用カメラ拡張基板とのB2B互換性はないが、この構成はOV5640の直接配線である。
[LibSSH-ESP32](https://github.com/ewpa/LibSSH-ESP32)の接続・鍵認証は別途実機検証する。

次の実機確認では、SD上の秘密鍵とPiホスト鍵指紋を設定し、SFTP認証→画像・ログ送信→受領通知→DONE→PIC電源遮断を確認する。
