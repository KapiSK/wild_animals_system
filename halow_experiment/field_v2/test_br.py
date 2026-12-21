import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import br_radio
import field


class StationTests(unittest.TestCase):
    def test_public_status(self):
        html = ('<script>var wifi_mode = "INFRASTRUCTURE";</script>'
                '<tr id="RSSI_ON_OFF" style="display:none"><td>Wireless Signal Strength</td>'
                '<td>-51 dBm</td></tr>')
        with patch.object(br_radio,"fetch",return_value=html) as fetch:
            self.assertEqual(br_radio.sample("192.168.50.20")["rssi_dbm"],-51)
            fetch.assert_called_once_with("192.168.50.20","/ssi/public/stat/sysst_main.htm")
        with patch.object(br_radio,"fetch",return_value=html.replace("INFRASTRUCTURE","AP")):
            self.assertIsNone(br_radio.sample("192.168.50.20")["rssi_dbm"])

    def test_signal(self):
        with patch.object(br_radio,"fetch",return_value="<tr><td>RSSI</td><td>−37&nbsp;dBm</td></tr>"):
            row = br_radio.sample("192.168.50.20")
        self.assertEqual(row["rssi_dbm"],-37)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)
            records = [row,dict(row,rssi_dbm=-41),dict(row,rssi_dbm=None),dict(row,rssi_dbm=0)]
            (path/"radio_tcp.jsonl").write_text("\n".join(map(json.dumps,records)))
            state={"profile":"s"}
            field.radio_stats(path,state)
            self.assertEqual(state["station_rssi_median_dbm"],-39)
            self.assertEqual(state["station_rssi_n"],2)

    def test_invalid(self):
        for html in ["RSSI 0 dBm","Threshold -87 dBm","<script>RSSI -11 dBm</script>",
                     "RSSI -44 dBm RSSI -88 dBm","RSSI -999 dBm","login"]:
            with patch.object(br_radio,"fetch",return_value=html):
                self.assertIsNone(br_radio.sample("192.168.50.20")["rssi_dbm"])
        with patch.object(br_radio,"fetch",side_effect=TimeoutError()):
            self.assertIsNone(br_radio.sample("192.168.50.20")["rssi_dbm"])
