# 実験4　エッジカメラの消費電力

## 修論用の測定結果

- [CdS自動制御の昼夜比較](cds_auto_2800/summary_20261228_215639_087426/測定結果.md) ／ [集計CSV](cds_auto_2800/summary_20261228_215639_087426/summary.csv) ／ [ESPログ照合表](cds_auto_2800/summary_20261228_215639_087426/log_match.csv)
- [待機時の1秒ごとの電流](20261228_power/idle01_seconds.csv) ／ [測定条件](20261228_power/conditions.csv) ／ [待機と強制制御の集計](20261228_power/summary_20261228_202314_416163/summary.csv)
- [単3形eneloop 12本での電池寿命試算](cds_auto_2800/電池寿命試算/試算.md) ／ [シナリオ別CSV](cds_auto_2800/電池寿命試算/電池寿命.csv) ／ [試算ツール](cds_auto_2800/電池寿命試算/試算.html)

CdS自動制御は実機ログで閾値2800を確認した。cds_auto_2000 はログ照合前の暫定集計であり、同じ試行を二重に集計しない。電池寿命には改造前の180秒間の待機測定と改造後の自動制御の結果を用いた。

## 比較用の測定と予備測定

- [強制消灯・点灯各3回](20261228_power/summary_20261228_202314_416163/測定結果.md) ／ [比較波形](20261228_power/summary_20261228_202314_416163/comparison.png) ／ [測定台帳](20261228_power/trials.csv)
- [昼間4回の記録と選定理由](20261228_power/day_4cycles/README.md) ／ [夜間の区間定義](20261228_power/night_3cycles/README.md) ／ [点灯予備測定](20261228_power/pilot_on_intervals.csv)

台帳の raw_file は各測定時の作業フォルダを基準とした相対パス。生波形は 追加実験フォルダ/runs/20261228_power/raw/ に保管し、Git管理から除外する。
