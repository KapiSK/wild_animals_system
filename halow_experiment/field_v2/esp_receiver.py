"""Prepare SD card metadata or run the ESP-only receiver on the Aterm LAN."""
import argparse
import csv
import statistics
import ipaddress
import json
import re
import socket
import socketserver
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common import append_json, load_config, utc
from prepare_corpus import load_images
from server import Receiver

OUT = ROOT / "results" / "esp24"


def report(log):
    groups = {}
    with log.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            phase = row["phase"]
            point = row["id"]
            if phase in ("tcp_Mbps", "image_ms"):
                point = point.rsplit("_", 1)[0]
            group = groups.setdefault(point, dict(rssi=[], tcp_Mbps={}, image_ms={}, state="", rtt=[]))
            if phase == "point":
                group["state"] = row["status"]
                if row["status"] == "start":
                    group["image_protocol"] = row["value"] or "http"
            elif phase == "rssi" and row["status"] == "ok" and row["esp_rssi_dbm"]:
                group["rssi"].append(int(row["esp_rssi_dbm"]))
            elif phase == "ping_ms" and row["status"] == "reply":
                group["rtt"].append(float(row["value"]))
            elif phase in ("ping_sent", "ping_recv") and row["status"] == "ok":
                group[phase] = int(row["value"])
            elif phase in ("tcp_Mbps", "image_ms"):
                group[phase][row["id"]] = row
    if not groups:
        raise ValueError("Empty SD log")
    def median(values):
        return statistics.median(values) if values else ""
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"summary_{time.time_ns()}.csv"
    with target.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(("point mode metres state esp_rssi_n esp_rssi_median_dbm tcp_method tcp_attempts tcp_n tcp_median_Mbps image_n ack_n median_ack_s unfinished "
                         "profile tcp_duration_s ping_sent ping_recv ping_loss_pct ping_min_ms ping_avg_ms ping_max_ms ping_mdev_ms ack_pct tcp_all_Mbps image_protocol").split())
        for point, g in groups.items():
            _, mode, distance, _ = point.rsplit("_", 3)
            tcp = list(g["tcp_Mbps"].values())
            images = list(g["image_ms"].values())
            speeds = [float(r["value"]) for r in tcp if r["status"] == "ok"]
            times = [float(r["value"])/1000 for r in images if r["status"] == "ack"]
            sent, recv = g.get("ping_sent"), g.get("ping_recv")
            loss = round(100*(1-recv/sent), 2) if sent and recv is not None else ""
            rtt = g["rtt"]
            stats = [round(fn(rtt), 3) for fn in (min, statistics.mean, max, statistics.pstdev)] if rtt else [""]*4
            writer.writerow([point, mode, int(distance[:-1]), g["state"], len(g["rssi"]),
                             median(g["rssi"]), "esp_raw_tcp", len(tcp), len(speeds),
                             median(speeds), len(images), len(times), median(times),
                             sum(r["status"] == "start" for r in tcp+images), "esp",
                             60 if "_v2_" in point else 10, sent, recv, loss, *stats,
                             round(100*len(times)/len(images), 2) if images else "",
                             ";".join(map(str, speeds)), g.get("image_protocol","http")])
    print(target)
    return target


def prepare(folder):
    images = load_images(folder / "manifest.csv", ["day", "night", "vegetation"])
    rows = []
    for image, name in zip(images, ["day", "night", "vegetation"]):
        if Path(image["path"]) != (folder / (name + ".jpg")).resolve():
            raise ValueError("Expected " + name + ".jpg")
        rows.append({key: image[key] for key in ("index", "bytes", "sha256")})
    target = OUT / "images.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"images": rows}), encoding="utf-8")
    print(target)


def measure(conn, duration=10):
    # Measure first-to-last receive time. Legacy sketches send for 10 s.
    conn.settimeout(5)
    first = conn.recv(65536)
    if not first:
        raise ValueError("no payload")
    start = end = time.monotonic()
    count = len(first)
    while True:
        elapsed = time.monotonic() - start
        if elapsed > duration + 4:
            raise ValueError("stream overrun")
        conn.settimeout(5)
        chunk = conn.recv(65536)
        if not chunk:
            break
        count += len(chunk)
        end = time.monotonic()
    span = end - start
    if span < duration - 0.25 or span <= 0:
        raise ValueError("short stream")
    return dict(bytes=count, seconds=span, Mbps=count * 8 / span / 1e6)


class Stream(socketserver.BaseRequestHandler):
    def handle(self):
        sock = self.request
        sock.settimeout(5)
        row = dict(utc=utc(), method="esp_raw_tcp", peer=self.client_address[0])
        try:
            with sock.makefile("rb") as stream:
                line = stream.readline(96)
            if not re.fullmatch(rb"esp24_[a-z0-9_]+\r?\n", line):
                raise ValueError("invalid trial id")
            row["id"] = line.strip().decode("ascii")
            sock.sendall(b"GO\n")
            row["duration_s"] = 60 if "_v2_" in row["id"] else 10
            row.update(measure(sock, row["duration_s"]))
            sock.sendall(f"OK {row['Mbps']:.6f}\n".encode())
        except (OSError, ValueError) as exc:
            row["error"] = str(exc)
        append_json(OUT / "tcp.jsonl", row)
        print(row, flush=True)


def receive(host, ftp=False):
    addr = ipaddress.IPv4Address(host)
    if not any(addr in ipaddress.ip_network(net) for net in
               ("192.168.0.0/16", "172.16.0.0/12", "10.0.0.0/8")):
        raise ValueError("Specify the receiver Pi's private Aterm LAN address")
    cfg = load_config(ROOT / "config.yaml")["server"]
    cfg.update(storage=str(OUT / "received"), read_timeout_s=190)
    from ftp_images import FTPReceiver, PORT
    factory, port = (FTPReceiver, PORT) if ftp else (Receiver, 8081)
    with factory((host, port), cfg) as images, socketserver.TCPServer((host, 5202), Stream) as tcp:
        print(f"ESP24 receiver {host} images {port} / TCP 5202", flush=True)
        worker = threading.Thread(target=images.serve_forever, daemon=True)
        worker.start()
        try:
            tcp.serve_forever()
        finally:
            images.shutdown()
            worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", type=Path, metavar="CORPUS")
    mode.add_argument("--rx", metavar="PI_IP")
    parser.add_argument("--ftp", action="store_true")
    mode.add_argument("--report", type=Path, metavar="SD_CSV")
    args = parser.parse_args()
    if args.prepare:
        prepare(args.prepare)
    elif args.report:
        report(args.report)
    else:
        try:
            receive(args.rx, args.ftp)
        except KeyboardInterrupt:
            pass
