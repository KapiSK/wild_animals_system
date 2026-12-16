# 自作エッジカメラ 本番設定手順書

KD01 設置用  |  2026年12月14日  |  system v2.0

対象は PIC16LF18313、XIAO ESP32S3 Plus、直結の OV5640 を使用する自作機です。最初に1台で撮影から電源遮断までを確認し、合格後にほかの機体へ展開します。

## 1. 本番の接続先を確認する

| 項目 | テスト | 本番 KD01 |
|---|---|---|
| カメラが接続する Wi-Fi | SLAB_KD01 | SLAB_KD01 |
| ESP に設定するホスト名 | kd01-rp4 | kd01-rp4 |
| エッジの有線 LAN 側 IP | 192.168.8.16 | 192.168.8.16 |
| FTP ポート・共通ユーザー | 2121 / camera | 2121 / camera |
| FTP サービス | wild-animal-camera-ftp-test | wild-animal-vendor-camera-ftp |

カメラは Wi-Fi、エッジは有線で同じ LAN に接続します。カメラからエッジへは FTP、エッジからクラウドへは SFTP で送信します。IP は前回の確認値です。設置時に再確認してください。

## 2. 本番エッジで受信準備を確認する

SSH で slab@kd01-rp4 に接続し、以下を実行します。

```bash
hostname -s
ip -br -4 addr show dev eth0
getent ahostsv4 kd01-rp4.local
systemctl is-active avahi-daemon kd-edge wild-animal-camera-inbox \
  wild-animal-vendor-camera-ftp
sudo ss -ltnp 'sport = :2121'
curl -fsS --max-time 10 http://127.0.0.1:8000/healthz
```

合格条件はホスト名が kd01-rp4、eth0 と名前解決の IP が一致、4サービスが active、LAN 側の 2121 が LISTEN、API が status=ok です。

```bash
curl --noproxy '*' --ignore-content-length --fail --show-error \
  --max-time 15 --user camera ftp://192.168.8.16:2121/status.json
```

プロンプトで FTP パスワードを入力します。応答の status が ok、role が edge、kinds に image と log があれば受信準備完了です。無線からの接続は実機で別途確認します。

<!-- page -->

# ESP の設定と書き込み

## 3. 本番用の作業コピーを作る

Windows のリポジトリ直下で PowerShell を開きます。Wi-Fi と FTP のパスワードは Git 管理外の transfer_secrets.h に保存します。以前の作業コピーには今回の更新が含まれないため、最新のスケッチからコピーしてください。

```powershell
$src = 'system v2.0/KD_edge_cam/esp/camera'
$work = Join-Path $env:LOCALAPPDATA ('KD01-' + (Get-Date -Format yyyyMMdd-HHmmss))
New-Item -ItemType Directory -Path $work -ErrorAction Stop
Copy-Item -LiteralPath $src -Destination $work -Recurse -Force
Set-Location (Join-Path $work 'camera')
if (-not (Test-Path transfer_secrets.h)) {
    Copy-Item transfer_secrets.h.example transfer_secrets.h
}
Get-Location
```

## 4. 共通設定と認証情報を確認する

camera.ino の namespace net はテストと本番で共通です。テスト側は edge-mdns-alias サービスが eth0 で kd01-rp4.local を公開します。

```cpp
constexpr char WIFI_SSID[] = "SLAB_KD01";
constexpr char WIFI_PASS[] = CAMERA_WIFI_PASSWORD;
constexpr uint32_t WIFI_TIMEOUT = 30000;
constexpr char PI_MDNS_HOST[] = "kd01-rp4";
```

transfer_secrets.h の既存定義を編集します。FTP モードではカメラの SD に SSH 秘密鍵を置く必要はありません。

```cpp
#define CAMERA_WIFI_PASSWORD "<Wi-Fiのパスワード>"
#define CAMERA_TRANSFER_MODE 1
#define CAMERA_FTP_PORT 2121
#define CAMERA_FTP_USER "camera"
#define CAMERA_FTP_PASSWORD "<本番FTPパスワード>"
```

FTP パスワードは本番エッジの次のファイルにある FTP_ACCOUNTS の camera 用の値です。Wi-Fi の認証情報とは別に確認します。

```text
/home/slab/project/wild_animals_system/KD_pi_server/.env.camera-ftp
```

## 5. Arduino IDE で検証して書き込む

今回の持ち込みでは、作業コピーの `transfer_config.h` で `#define CAMERA_FLASH_ENABLED 0` を確認します。CDS回路を修正して明暗で値が変わることを確認したら、`1` に変更して再書き込みします。

作業コピーの camera.ino を開きます。ボードは XIAO ESP32S3 Plus、PSRAM は OPI PSRAM、ArduinoJson は検証時 7.0.4 です。Flash と Partition Scheme は実機で撮影・SD 保存に成功した組み合わせを使います。以前エラーになった huge_app の固定指定は外します。

「検証」成功後に書き込み、115200 bps でシリアルモニターを開きます。起動ログの [BOOT] MAC Address を機体ごとに控えます。

<!-- page -->

# PIC の設定と実機確認

## 6. PIC16LF18313 の設定を照合する

MPLAB X IDE で対象デバイスを PIC16LF18313、コンパイラを XC8 に設定し、system v2.0/KD_edge_cam/pic/main.c を使用します。現在の書き込み内容が不明な場合は、ソースとビルド結果を確認してから対象機に書き込みます。

| 項目 | ソース上の設定・動作 |
|---|---|
| 電源・クロック | 3.3 V 想定、内部 1 MHz |
| 起動時 | LED 点滅後、PIR 安定化待ち 35 秒 |
| PIR 判定 | 中心 1.10 V、約 0.55 V 以下または 1.65 V 以上 |
| 再検知 | 一度しきい値の内側に戻ると検知を再開 |
| ESP 給電 | 起動待ち約 3 秒、DONE 待ち最大 180 秒 |
| 撮影抑制 | 電源遮断後に WDT 105 回、概算 3 分 30 秒 |
| 定期起動 | 初回は PIC 起動から、以後は ESP 電源遮断から約 6 時間 |

RA0 は給電制御、RA1 は ESP GPIO3 の DONE 入力、RA2 は PIR、RA4 は ESP GPIO5 への信号、RA5 は LED です。実機配線と照合してください。

## 7. 撮影と SD 保存を確認する

1. 未送信のテスト画像が残っていないか確認します。残っていると本番へ再送されます。使用済み機体では SD の /seq.txt と未送信データを保全し、過去のサイクル ID との重複を防ぎます。
2. PIC 起動後に安定化を待ち、PIR の前を横切ります。4枚撮影し、最初の1枚を破棄して JPEG 3枚を保存します。解像度は 1600 × 1200、撮影間の待ちは 500 ms です。
3. SD の /archive/ 配下で MAC と連番の組み合わせを確認します。枝番は 1～3 です。照明無効時は `[LED ] Flash OFF (disabled)` が出て、CDS が 0 でも消灯し、末尾は昼モードの d になります。夜間も起動・撮影・転送は続きます。CDS連動時は 2800 未満で点灯し末尾が n、2800 以上で消灯し末尾が d になります。
4. 起動ログとエッジの受信サイクル ID を照合します。転送候補は1起動で最大3サイクル、転送時間の予算は60秒です。滞留分がある場合は今回の撮影分が後の起動で届くことがあります。

## 8. 給電停止と定期起動を確認する

USB 給電を外した実運用構成で、DONE 後に ESP の給電が切れることを確認します。PIR 撮影後は動きを避け、約6時間後に同じ MAC の新しいサイクルがエッジに届くことを確認します。途中で撮影すると計時は再開します。

定期起動も通常の撮影・転送を行います。通信失敗や DONE タイムアウトでも電源遮断時に計時が再開します。撮影抑制時間は6時間に含まれます。

<!-- page -->

# 受信・クラウド連携と設置判定

## 9. 本番エッジとクラウドでログを確認する

本番エッジで以下を実行し、カメラを起動します。監視終了は Ctrl + C です。

```bash
sudo journalctl -f --no-pager -u wild-animal-vendor-camera-ftp \
  -u wild-animal-camera-inbox -u kd-edge
```

ESP 側で Wi-Fi の IP 取得、mDNS の Host found、FTP の Connection/login OK、[UPLOAD] Success!、[SHUTDOWN] の順に確認します。エッジでは同じサイクルの images=[1, 2, 3]、complete=True を確認します。

本番クラウドでは転送対象のサイクルを使って確認します。

```bash
sudo journalctl --since '15 minutes ago' --no-pager \
  -u wild-animal-cloud-sftp-inbox -u wild-animal-server-main | tail -100
curl -fsS --max-time 10 http://127.0.0.1:8000/healthz
```

エッジで forwarded=true を確認し、クラウドの管理画面で受信した送信元 ID と設置台帳を照合します。「カメラ登録」で管理用 ID・名前・位置・通知先を設定し、次の転送対象で画像、推論、通知対象ならメール受信を確認します。

## 10. 症状別の確認先

| 症状 | 確認する場所 |
|---|---|
| STA Connected 後に IP が付かない | AP の DHCP、割り当て範囲、接続先 SSID |
| mDNS 解決失敗 | kd01-rp4 の綴り、Avahi、無線と有線の端末間通信 |
| FTP 接続・認証失敗 | eth0 の IP、FTP_HOST、2121、camera のパスワード |
| ログイン後に転送失敗 | FTP パッシブポート、受信サービス、保存先と空き容量 |
| 受領確認が返らない | FTP_SHARED_ROOT と受信側 TRANSFER_ROOT の一致 |
| 定期撮影が Web に出ない | エッジの受信・推論ログで転送判定を確認 |

## 設置記録

機体番号 __________________　設置場所 __________________　担当者 ______________

MAC __________________________　管理用 ID ______________　確認日 ______________

□ 昼夜の向き・照明　 □ 画像3枚とログ受領　 □ 電源遮断　 □ 約6時間後の再受信

□ クラウド転送・推論　 □ 通知対象のメール　 □ 24時間の連続運転　 □ 設置完了
