# インターネットのない現地でのFTP測定

## 出発前

- Windows x64、.NET Framework 4.x、OpenSSHクライアントを使用。PCにこのフォルダをコピーし、コマンドプロンプトで `ssh -V` と `FieldTest.exe --preview` を確認する。previewでは入力練習ができる。PCにPythonやネット接続は不要。
- 送信側の管理LANにPCとhalow-sのUSB-LAN、ec-testのeth0を接続する。スイッチだけで使うなら固定IP例は順に 192.168.77.10、192.168.77.20、192.168.77.30（各 /24、ゲートウェイなし）。このアドレスは設定例。両PiへSSH接続してホスト名を確認しておく。halow-sのeth0はBR用、ec-testのwlan0はHaLow用。
- ESPはFTP版スケッチを書き込み、microSDに3枚のJPEG、images.json、接続情報とftp_passwordを入れたwifi.jsonを用意する。PCとUSBデータケーブルで接続。シリアルモニターは閉じる。
- 研究室のWi-Fiを切り、現地と同じ配線で次の手順を各構成で1回ずつ試す。時計と電源も確認する。

## 受信地点で電源投入後に1回

各受信Piの端末または現地の管理LAN経由のSSHで実行する。受信Piに直接キーボードとモニターを接続してもよい。自動起動は未設定。再起動後は再度実行する。

**es-test**　silex親機のLANに接続。まず `ss -ltnp 'sport = :5201'` で確認する。既存のiperf3が測定IPで待ち受けている場合は下のコマンドを使う。空いていれば `--existing-iperf` を外す。

```bash
cd ~/halow_experiment
nohup python3 -u field_v2/field.py --profiles field_v2/profiles.lab.yaml rx s --ftp --existing-iperf > ~/halow-rx.log 2>&1 < /dev/null &
echo $! > ~/halow-rx.pid
sleep 3
tail ~/halow-rx.log
ss -ltn 'sport = :2121 or sport = :5201'
```

**wifi24-rx**　AtermのLANに接続。

```bash
cd ~/halow_experiment
nohup ./field-python -u field_v2/esp_receiver.py --rx 192.168.8.10 --ftp > ~/esp-rx.log 2>&1 < /dev/null &
echo $! > ~/esp-rx.pid
sleep 3
tail ~/esp-rx.log
ss -ltn 'sport = :2121 or sport = :5202'
```

両方のポートでLISTENを確認し、SSHを終了して近距離でbenchを行う。受信Piはそのまま固定し、送信機とPCを持って移動する。

## 各測定地点

1. FieldTest.exeを開く。s（silex）、b（BeatCraft）、esp（ESP32）のいずれかを入力する。
2. bench（1イベント）、pilot（3）、field（10）、edge（限界測定1）のモードと距離を入力する。1イベントは300 KB×3枚。
3. Piなら管理IPとSSH認証、ESPならCOM番号を指定する。測定中は接続を維持する。完了応答の件数を確認して次の構成へ進む。終了はq。
4. 測定地点・設置条件・測定順を控える。PCの表示は操作用。送信Piの `~/halow_experiment/results/field_v2/logs/`、es-testの `results/field_v2/received/`、ESPのSDの `esp24.csv`、wifi24-rxの `results/esp24/` を回収する。

実験終了時は両受信Piに戻り、書き込み完了後に各Piを通常の手順でシャットダウンする。
