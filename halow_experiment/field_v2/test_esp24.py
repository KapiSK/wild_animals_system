import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import esp_receiver as esp
from prepare_corpus import prepare
from PIL import Image


class EspTests(unittest.TestCase):
    def test_summary(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(esp, "OUT", Path(temp)):
            log = Path(temp) / "esp24.csv"
            log.write_text("""id,phase,status,uptime_ms,esp_rssi_dbm,value
esp24_a_field_10m_b,rssi,ok,1,-77,
esp24_a_field_10m_b_t1,tcp_Mbps,start,2,-76,
esp24_a_field_10m_b_t1,tcp_Mbps,ok,3,-76,2.4
esp24_a_field_10m_b_i1,image_ms,start,4,-75,
esp24_a_field_10m_b_i1,image_ms,ack,5,-74,1200
esp24_a_field_10m_b_i2,image_ms,start,6,-73,
esp24_a_field_10m_b_i2,image_ms,failed,7,,4000
esp24_a_field_10m_b_i3,image_ms,start,8,,
""", encoding="utf-8")
            with esp.report(log).open(encoding="utf-8-sig") as f:
                row = next(esp.csv.DictReader(f))
            self.assertEqual(row["tcp_median_Mbps"], "2.4")
            self.assertEqual(row["image_n"], "3")
            self.assertEqual(row["ack_n"], "1")
            self.assertEqual(row["unfinished"], "1")
            self.assertEqual(row["median_ack_s"], "1.2")

    def test_sd_manifest(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(esp, "OUT", Path(temp)):
            folder = Path(temp)
            for name in ("day", "night", "vegetation"):
                Image.new("RGB", (4, 4)).save(folder / (name + ".jpg"))
            rows = prepare(folder)
            esp.prepare(folder)
            meta = json.loads((folder / "images.json").read_text())["images"]
            self.assertEqual([im["index"] for im in meta], [1,2,3])
            self.assertEqual([im["sha256"] for im in meta], [r["sha256"] for r in rows])
            (folder / "day.jpg").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                esp.prepare(folder)

    def test_tcp(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(esp, "OUT", Path(temp)), \
             esp.socketserver.TCPServer(("127.0.0.1", 0), esp.Stream) as server:
            worker = threading.Thread(target=server.handle_request, daemon=True)
            worker.start()
            with socket.create_connection(server.server_address, timeout=15) as client:
                client.sendall(b"esp24_test_t1\r\n")
                with client.makefile("rb") as reader:
                    self.assertEqual(reader.readline(), b"GO\n")
                    for _ in range(101):
                        client.sendall(bytes(4096))
                        esp.time.sleep(0.1)
                    client.shutdown(socket.SHUT_WR)
                    self.assertTrue(reader.readline().startswith(b"OK "))
            worker.join(2)
            row = json.loads((esp.OUT / "tcp.jsonl").read_text())
            self.assertEqual(row["bytes"], 101*4096)
            self.assertAlmostEqual(row["Mbps"], 8*101*4096/row["seconds"]/1e6)

    def test_short_stream(self):
        a,b = socket.socketpair()
        with a,b:
            a.sendall(b"data")
            a.shutdown(socket.SHUT_WR)
            with self.assertRaisesRegex(ValueError, "short stream"):
                esp.measure(b)
