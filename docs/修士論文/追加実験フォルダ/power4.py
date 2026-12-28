"""実験4の測定台帳を作り、選択区間の平均電流から電力量を計算する。"""
import argparse
import csv
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean, stdev

SUMMARY_ROOT = Path(__file__).resolve().parents[1] / "データ" / "実験4"


def write(file, header, rows):
    with file.open("x", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header.split(","))
        w.writerows(rows)


def init(folder):
    folder.mkdir(parents=True)
    for sub in ("raw", "logs", "screenshots"):
        (folder / sub).mkdir()
    rows = []
    for state, mode, count in [("idle", "", 1), ("night", 2, 10), ("day", 0, 10),
                               ("cooldown", "", 1), ("heartbeat", "", 1)]:
        for i in range(1, count + 1):
            key = f"{state}{i:02}"
            rows.append([key, state, mode, "full", "", f"raw/{key}.csv", 4.8] + [""] * 10)
    write(folder / "trials.csv",
          "trial,state,mode,segment,status,raw_file,voltage_V,duration_s,mean_mA,peak_mA,"
          "cycle_id,rssi_dBm,bytes,sample_rate_Hz,start_s,notes,end_s", rows)
    write(folder / "conditions.csv", "field,value", [
        ["prepared", datetime.now().astimezone().isoformat()], ["date", ""], ["board_id", ""],
        ["camera", "XIAO ESP32S3 Plus + OV5640"], ["input", "J1"], ["AP", "UD-LT2"],
        ["distance_m", ""], ["instrument", ""], ["software_version", ""],
        ["peak_check_method", ""], ["peak_check_mA", ""], ["battery_Wh", ""],
        ["usable_fraction", ""], ["notes", ""]])
    write(folder / "ratings.csv", "device,W,basis,source", [
        ["Raspberry Pi 4B", 15.3, "公式電源の出力容量 5.1 V × 3 A", "https://www.raspberrypi.com/products/type-c-power-supply/"],
        ["UD-LT2", 6.2, "標準消費電力 (typ)", "https://www.iodata.jp/product/lan/appliance/ud-lt2/spec.htm"]])
    print(folder)


def summarize(folder, *, cds=False):
    groups = defaultdict(list)
    rows = []
    seen = set()
    with (folder / "trials.csv").open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            key, state, seg = r["trial"], r["state"], r["segment"]
            if r["status"] in ("", "exclude", "pilot"):
                continue
            if r["status"] != "ok" or not key or (key, seg) in seen:
                raise ValueError(f"{key}: status または試行IDの重複を確認")
            seen.add((key, seg))
            if state not in ("idle", "night", "day", "cooldown", "heartbeat") or seg not in ("full", "A", "B"):
                raise ValueError(f"{key}: 区間・状態を確認")
            if state in ("day", "night") and r["mode"] != ("1" if cds else {"day":"0","night":"2"}[state]):
                raise ValueError(f"{key}: 照明設定が不一致")
            raw = folder / r["raw_file"]
            if not raw.is_file() or raw.stat().st_size == 0:
                raise ValueError(f"{key}: 波形原本がありません")
            v, t, current, peak = [float(r[k]) for k in ("voltage_V","duration_s","mean_mA","peak_mA")]
            if not all(math.isfinite(x) and x > 0 for x in (v,t,current,peak)) or peak < current:
                raise ValueError(f"{key}: 電圧・時間・電流・単位を確認")
            if peak >= 1000:
                raise ValueError(f"{key}: PPK2測定上限以上のため要確認")
            if r["start_s"] or r["end_s"]:
                span = float(r["end_s"]) - float(r["start_s"])
                if not math.isclose(span, t, abs_tol=0.002):
                    raise ValueError(f"{key}: 選択範囲と時間が不一致")
            q = current * t
            energy = q * v / 3600
            rows.append([key, state, seg, t, v*current, peak, q, q/3600, energy])
            groups[state, seg].append((t, v*current, peak, energy))
    if not rows:
        raise ValueError("status=ok の測定がありません")
    dest = SUMMARY_ROOT / folder.resolve().name / datetime.now().strftime("summary_%Y%m%d_%H%M%S_%f")
    dest.mkdir(parents=True)
    (dest / "trials.csv").write_bytes((folder / "trials.csv").read_bytes())
    write(dest/"energy.csv", "trial,state,segment,s,mean_mW,peak_mA,mC,mAh,mWh", rows)
    stats = []
    for (state, seg), values in groups.items():
        t,p,peak,e = zip(*values)
        stats.append([state,seg,len(e),mean(t),mean(p),max(peak),mean(e),stdev(e) if len(e)>1 else ""])
    write(dest/"summary.csv", "state,segment,n,mean_s,mean_mW,max_mA,mean_mWh,sd_mWh", stats)
    print(dest)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["init", "summary", "summary-cds"])
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    try:
        if args.action == "init":
            init(args.folder)
        else:
            summarize(args.folder, cds=args.action == "summary-cds")
    except (ValueError, OSError, KeyError) as exc:
        cli.error(str(exc))
