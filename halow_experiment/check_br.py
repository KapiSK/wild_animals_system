"""Check only the public BR status display through the lab sender."""
from pathlib import Path
import subprocess, time

probe = r'''
import http.client, socket, re, urllib.parse, html
assert socket.gethostname().split(".")[0]=="halow-s"
url="http://192.168.50.2/"
pending=[urllib.parse.urljoin(url,"/ssi/public/stat/sysst_main.htm")]
seen=set()
while pending and len(seen)<6:
    u=pending.pop(0)
    if u in seen: continue
    seen.add(u)
    path=urllib.parse.urlsplit(u)
    if path.scheme!="http" or path.netloc!="192.168.50.2" or path.query: continue
    c=http.client.HTTPConnection(path.hostname,80,timeout=5,source_address=("192.168.50.20",0))
    c.request("GET",path.path)
    r=c.getresponse()
    b=r.read(524288)
    print(path.path,r.status,len(b),r.getheader("Content-Type"))
    c.close()
    if r.status in (301,302,307,308):
        pending.append(urllib.parse.urljoin(u,r.getheader("Location","")))
        continue
    if r.status!=200: continue
    try: s=b.decode("utf8")
    except UnicodeError: s=b.decode("cp932","replace")
    for match in re.finditer(r"""<(?:i?frame|script)\b[^>]*?\bsrc\s*=\s*["']?([^"' >]+)""",s,re.I):
        src=match.group(1)
        print("resource",src.split("?")[0])
        if "frame" in match.group(0)[:10].lower() and not re.search("menu|head|nav",src,re.I):
            pending.append(urllib.parse.urljoin(u,src))
    for m in list(re.finditer(r'rssi|dBm|signal strength|受信強度|電波強度|setInterval|refresh|location.href|status\.html',s,re.I))[:12]:
        part=re.sub(r"\s+"," ",s[max(0,m.start()-70):m.end()+90])
        if not re.search("password|token|session|cookie|nonce",part,re.I): print(part)
'''
collector=(Path(__file__).parent/'field_v2/br_radio.py').read_text(encoding='utf-8').split('if __name__')[0]
probe += "\n"+collector+'\nfor _ in range(3):\n    print("LIVE",sample("192.168.50.20"))\n    time.sleep(1)\n'
log=Path(__file__).parent/'results'/time.strftime('br-display-%Y%m%d-%H%M%S.txt')
log.write_text("Waiting for Enter")
input("Press ENTER when ready to sign in to halow-s, then type the SSH password promptly: ")
log.write_text("Connecting")
p=subprocess.run(["ssh","-T","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=6",
                  "slab@172.21.176.128","python3 -"],input=probe.encode(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
log.write_bytes(p.stdout+b"\n"+p.stderr+f"\nexit {p.returncode}".encode())
print(log.read_text(encoding="utf-8",errors="replace").encode("ascii","replace").decode())
print(log)
