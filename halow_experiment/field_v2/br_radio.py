"""Read the BR-100AH station's public status, without storing page contents."""
import argparse
import datetime
import http.client
import ipaddress
import json
import re
import time
from html.parser import HTMLParser
from pathlib import Path

HOST = "192.168.50.2"
STATUS_PATH = "/ssi/public/stat/sysst_main.htm"


class Status(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.hidden = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden = True

    def handle_endtag(self, tag):
        if tag in ("script","style"):
            self.hidden = False

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)

    def strength(self):
        text = " ".join(self.text).replace("−","-")
        values = re.findall(r"(?:\bRSSI\b|受信信号強度|電波強度|Signal Strength)\s*(?:\(dBm\))?\s*[:：]?\s*(-\d{1,3})\s*dBm\b",text,re.I)
        if len(values)==1 and -150 <= int(values[0]) < 0:
            return int(values[0])
        return None


def fetch(source, path):
    conn = http.client.HTTPConnection(HOST,timeout=1.5,source_address=(source,0))
    try:
        conn.request("GET",path,headers={"Cache-Control":"no-cache","Connection":"close"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        body = response.read(524289)
        if len(body)>524288:
            raise ValueError("status page too large")
        try:
            return body.decode("utf-8")
        except UnicodeDecodeError:
            return body.decode("cp932","replace")
    finally:
        conn.close()


def sample(source):
    result = dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  source="BR-100AH",direction="AP to station",rssi_dbm=None)
    try:
        if ipaddress.IPv4Address(source) not in ipaddress.IPv4Network("192.168.50.0/24"):
            raise ValueError("source outside lab network")
        body = fetch(source, STATUS_PATH)
        mode = re.search(r'var\s+wifi_mode\s*=\s*"([^"]+)"', body)
        if mode and mode.group(1) != "INFRASTRUCTURE":
            raise ValueError("BR is not in station mode")
        page = Status()
        page.feed(body)
        result["rssi_dbm"] = page.strength()
        if result["rssi_dbm"] is None:
            raise ValueError("missing or ambiguous station RSSI")
    except (ValueError,OSError,http.client.HTTPException) as exc:
        result["error"]=str(exc)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--source",default="192.168.50.20")
    parser.add_argument("--samples",type=int,default=1,help="0 for continuous")
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    count=0
    while not args.samples or count<args.samples:
        start=time.monotonic()
        row=json.dumps(sample(args.source))
        if args.output:
            with args.output.open("a",encoding="utf-8") as f:
                print(row,file=f)
        else:
            print(row,flush=True)
        count+=1
        if count!=args.samples:
            time.sleep(max(0.1,1-(time.monotonic()-start)))
