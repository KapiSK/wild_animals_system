"""Build field-only distance charts from a single report. Keep repeated runs separate."""
import csv
import math
from collections import defaultdict
from pathlib import Path

SERIES = {
    "s": ("silex", "#006d77", "o"),
    "b": ("BeatCraft", "#3658ae", "s"),
    "esp": ("ESP32-S3", "#c34b16", "^"),
}
CHARTS = [
    ("rssi", "Received signal strength", "Median RSSI (dBm)", None),
    ("tcp", "TCP throughput at the receiver", "Median throughput (Mbps)", "tcp_median_Mbps"),
    ("loss", "ICMP packet loss", "Packet loss (%)", "ping_loss_pct"),
    ("success", "Three-image events acknowledged", "On-time acknowledgements (%)", "ack_pct"),
    ("time", "Time to acknowledge three images", "Median time for successful events (s)", "median_ack_s"),
]


def read_ap(path, known):
    samples = defaultdict(list)
    if path:
        with Path(path).open(encoding="utf-8-sig",newline="") as f:
            reader = csv.DictReader(f)
            if not {"point","rssi_dbm"}.issubset(reader.fieldnames or []):
                raise ValueError("親機RSSIのCSVには point,rssi_dbm が必要です")
            for row in reader:
                if not row["rssi_dbm"]:
                    continue
                point = row["point"].strip()
                value = float(row["rssi_dbm"])
                if point not in known or not -150 <= value < 0:
                    raise ValueError(f"親機RSSIの地点IDまたは値を確認してください ({reader.line_num}行目)")
                samples[point].append(value)
    return samples


def generate(csv_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    folder = csv_path.with_suffix("")
    folder.mkdir(exist_ok=True)
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        records = list(csv.DictReader(f))
    with (folder/"ap_rssi_template.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["point","profile","metres","utc","rssi_dbm"])
        for r in records:
            if r["profile"] in ("s","b"):
                writer.writerow([r["point"],r["profile"],r["metres"],"",""])
    for mode in ("field","pilot","bench","edge"):
        rows = [r for r in records if r["mode"]==mode and r["tcp_duration_s"]=="60"
                and r["state"] in ("finished","bench_needs_review")]
        if not rows:
            continue
        for name,title,unit,key in CHARTS:
            fig,ax = plt.subplots(figsize=(9,5.2))
            fig.subplots_adjust(left=.13,right=.95,top=.78,bottom=.19)
            fig.text(.13,.91,title,fontsize=17,weight="bold",color="#153248")
            fig.text(.13,.84,mode.upper()+"   /   One marker per run   /   Missing values omitted",
                     fontsize=10,color="#466179")
            for profile,(label,color,mark) in SERIES.items():
                fields = [(key,label)] if key else [
                    ("ap_rssi_median_dbm",label+" at AP"),
                    ("station_rssi_median_dbm",label+" at station"),
                    ("esp_rssi_median_dbm",label+" at station")]
                for metric,legend in fields:
                    values = [(int(r["metres"]),float(r[metric])) for r in rows
                              if r["profile"]==profile and r.get(metric) and math.isfinite(float(r[metric]))]
                    if values:
                        x,y = zip(*values)
                        ax.scatter(x,y,s=60,marker=mark,label=legend,edgecolors=color,linewidths=1.6,
                                   facecolors="none" if metric=="ap_rssi_median_dbm" else color,alpha=.85)
            ax.set_xlabel("Distance (m)")
            ax.set_ylabel(unit)
            ax.grid(axis="y",color="#dce6ec")
            ax.set_axisbelow(True)
            ax.spines["right"].set_visible(False)
            ax.spines["top"].set_visible(False)
            distances = sorted({int(r["metres"]) for r in rows})
            if len(distances)==1:
                ax.set_xticks(distances)
            if name in ("loss","success"):
                ax.set_ylim(-4,104)
            elif key:
                ax.set_ylim(bottom=0)
            if ax.collections:
                ax.legend(loc="upper center",bbox_to_anchor=(.5,-.18),ncol=4,frameon=False,fontsize=9)
            else:
                ax.text(.5,.5,"No valid measurements",transform=ax.transAxes,ha="center")
            fig.savefig(folder/f"{mode}_{name}.png",dpi=160,bbox_inches="tight")
            plt.close(fig)
    print(folder)
    return folder
