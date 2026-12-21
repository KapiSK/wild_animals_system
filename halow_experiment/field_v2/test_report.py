import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import field
import esp_receiver
import plots


class ReportTests(unittest.TestCase):
    def test_combined_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            logs = root/"logs"
            for key in ("s", "b"):
                folder = logs/key
                tcp = folder/"iperf_1"
                tcp.mkdir(parents=True)
                field.put(folder/"point.json", dict(profile=key, mode="field", metres=50,
                    state="finished", parameters={"ap_duty_window_s":1},
                    tcp_duration_s=60,ping_sent=30,ping_recv=27))
                field.put(folder/"ping.json", {"out":"rtt min/avg/max/mdev = 1.0/2.5/3.0/0.2 ms"})
                for i,bps in enumerate([400000,500000,None,600000]):
                    field.put(tcp/f"{i:03}.json",dict(returncode=0,receiver=dict(bits_per_second=bps)))
                jobs = folder/"run_test"/"jobs"
                jobs.mkdir(parents=True)
                trials = []
                for i, status in enumerate(["success","failed","route_or_setup_failed"]):
                    trial = dict(cycle_id=str(i), status=status, image_count=3, images=[], planned_utc="2026-12-21T00:00:00Z",
                                 ack_received=i==0, complete_ms=4250 if i==0 else None)
                    field.put(jobs/f"{i}.json",trial)
                    trials.append(json.dumps(trial))
                (jobs.parent/"trials.jsonl").write_text("\n".join(trials))
            (logs/"b"/"radio_tcp.jsonl").write_text("\n".join(json.dumps(dict(raw=dict(
                returncode=0,stdout=f"signal: {value} dBm\nsignal avg: -30 dBm")))
                for value in [-61,-63,0]))
            ap = root/"ap.csv"
            ap.write_text("point,rssi_dbm\ns,-75\ns,-77\n")
            sd = root/"esp24.csv"
            sd.write_text("""id,phase,status,uptime_ms,esp_rssi_dbm,value
esp24_ab_v2_field_50m_d,rssi,ok,100,-64,
esp24_ab_v2_field_50m_d,ping_sent,ok,101,-64,30
esp24_ab_v2_field_50m_d,ping_recv,ok,102,-64,0
esp24_ab_v2_field_50m_d_i1,image_ms,failed,103,-64,11000
esp24_ab_v2_field_50m_d,point,finished,104,-64,
""")
            with patch.object(field,"RESULTS",root), patch.object(field,"LOG",logs), patch.object(esp_receiver,"OUT",root):
                report = field.report(None,sd,ap)
            with report.open(encoding="utf-8-sig") as f:
                rows = {row["profile"]:row for row in csv.DictReader(f)}
            self.assertEqual(rows["s"]["ap_rssi_median_dbm"],"-76.0")
            self.assertEqual(rows["b"]["station_rssi_median_dbm"],"-62.0")
            self.assertEqual(rows["s"]["ping_avg_ms"],"2.5")
            self.assertEqual(rows["s"]["ping_loss_pct"],"10.0")
            self.assertEqual(rows["s"]["tcp_median_Mbps"],"0.5")
            self.assertEqual(rows["s"]["ack_pct"],"50.0")
            self.assertEqual(rows["s"]["median_ack_s"],"4.25")
            self.assertEqual(rows["esp"]["ping_loss_pct"],"100.0")
            self.assertEqual(rows["esp"]["ack_pct"],"0.0")
            self.assertEqual(rows["esp"]["tcp_median_Mbps"],"")
            self.assertEqual(rows["esp"]["median_ack_s"],"")
            self.assertEqual(len(list(report.with_suffix("").glob("field_*.png"))),5)
            ap.write_text("point,rssi_dbm\ns,0\n")
            with self.assertRaises(ValueError):
                plots.read_ap(ap, {"s"})
