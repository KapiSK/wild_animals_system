"""Read-only harness checks and real JPEG round-trip on a temporary loopback listener."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml
import field
from common import digest
from sender import send_event
from server import Receiver


class FieldTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContextCompat(tempfile.TemporaryDirectory()))
        with (field.BASE / "profiles.yaml").open(encoding="utf-8") as f:
            self.data = yaml.safe_load(f)
        self.profiles = self.base / "profiles.yaml"

    def enterContextCompat(self, obj):
        self.addCleanup(obj.cleanup)
        return obj.name

    def fixture_profile(self, key="s"):
        self.data["profiles"][key].update(
            tx_if="mockTX", rx_if="mockRX", tx_ip="192.168.50.3", rx_ip="192.168.50.2")
        self.profiles.write_text(yaml.safe_dump(self.data), encoding="utf-8")
        return field.profile(key, self.profiles)

    def test_unconfigured_rejects_both_profiles(self):
        self.assertEqual(field.PROFILES, ("s", "b"))
        for key in field.PROFILES:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "tx_if"):
                field.profile(key)

    def test_public_remote_rejected(self):
        self.fixture_profile()
        self.data["profiles"]["s"]["rx_ip"] = "8.8.8.8"
        self.profiles.write_text(yaml.safe_dump(self.data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "プライベートIPv4"):
            field.profile("s", self.profiles)

    def test_plans_match_protocol(self):
        for key in field.PROFILES:
            p = self.fixture_profile(key)
            for mode, metres, expected in (
                ("bench", 1, 1), ("pilot", 300, 3), ("field", 300, 10),
                ("field", 200, 10), ("pilot", 50, 3), ("edge", 250, 1)):
                with self.subTest(key=key, mode=mode, metres=metres):
                    c, n = field.config(p, key, mode, metres, self.base)
                    self.assertEqual(n, expected)
                    self.assertEqual(c["iperf"]["duration_s"], 60)
                    self.assertGreater(c["iperf"]["timeout_s"], 60)
                    self.assertEqual(c["iperf"]["trials"], 1 if mode == "bench" else 3)
                    self.assertEqual(c["sender"]["event_deadline_s"], 180 if mode == "edge" else 120)
                    self.assertTrue(c["sender"]["enforce_route"])

    def test_simulated_route_binds_source_and_interface_both_ends(self):
        p = self.fixture_profile()
        for side, remote_side in (("tx", "rx"), ("rx", "tx")):
            local, remote, iface = p[side+"_ip"], p[remote_side+"_ip"], p[side+"_if"]
            addr = {"rc":0, "out":json.dumps([{"addr_info":[{"local":local}]}])}
            for actual in (iface, "wrong"):
                route = {"rc":0, "out":json.dumps([{"dev":actual}])}
                with self.subTest(side=side, actual=actual), patch.object(field,"call",side_effect=[addr,route]) as call:
                    self.assertEqual(field.route(p, side)["ok"], actual==iface)
                    self.assertEqual(call.call_args.args[0], ["ip","-j","-4","route","get",remote,"from",local])

    def test_bad_route_halts_before_any_transfer(self):
        p = self.fixture_profile()
        with patch.object(field,"LOG",self.base/"logs"), patch.object(field,"endpoint_check"), \
             patch.object(field.shutil,"which",return_value="fixture"), patch.object(field,"call") as command, \
             patch.object(field,"route",return_value={"ok":False,"reason":"fixture wrong IF"}), \
             patch.object(field.sp,"Popen") as popen, patch.object(field.sp,"run") as run:
            self.assertEqual(field.run(p,"s","field",10),2)
            command.assert_not_called()
            popen.assert_not_called()
            run.assert_not_called()
        record = next((self.base/"logs").glob("*/point.json"))
        self.assertEqual(json.loads(record.read_text(encoding="utf-8"))["state"],"route_failed")

    def test_jpeg_round_trip_verifies_bytes_and_ack(self):
        from PIL import Image
        images = []
        for n in range(1, 4):
            img = self.base/f"{n}.jpg"
            Image.new("RGB", (8, 8), (0, n*25, 0)).save(img)
            content = img.read_bytes()
            images.append(dict(index=n, bytes=len(content), sha256=digest(content), path=str(img)))
        with Receiver(("127.0.0.1", 0), {"storage":str(self.base/"received"),"max_image_bytes":1000000}) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                res = send_event(dict(host="127.0.0.1",port=server.server_port,source_ip="127.0.0.1",
                    connect_timeout_s=2,event_deadline_s=8,max_retries=0,reuse_connection=True),
                    dict(device_id="bench", cycle_id="local_test", images=images))
                self.assertEqual(res["status"], "success", res)
                self.assertTrue(res["ack_received"])
                self.assertEqual(res["image_acks"], [1,2,3])
                for img in images:
                    got = self.base/"received"/"bench"/"local_test"/f'{img["index"]}.jpg'
                    self.assertEqual(digest(got.read_bytes()),img["sha256"])
            finally:
                server.shutdown()
                thread.join(2)


if __name__ == "__main__":
    unittest.main()
