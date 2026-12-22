"""Two 1 MHz HaLow sender setups, one silex AP. Linux measurement; no network changes."""
import argparse, csv, datetime as dt, ipaddress, json, os, re, shutil, signal
import statistics, subprocess as sp, sys, time, uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent
CORE = BASE.parent
sys.path.insert(0, str(CORE))
RESULTS = CORE / "results" / "field_v2"
LOG = RESULTS / "logs"
RECEIVED = RESULTS / "received"
PY = sys.executable
PROFILES = ("s", "b")
MODES = ("bench","pilot","field","edge")
REPS = {"bench":1, "pilot":3, "field":10, "edge":1}

def stamp():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")

def put(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def call(args, limit=8):
    try:
        p=sp.run(args, timeout=limit, capture_output=True, text=True, errors="replace",
                 env={**os.environ,"LC_ALL":"C"})
        return dict(cmd=args, rc=p.returncode, out=p.stdout, err=p.stderr)
    except (OSError,sp.TimeoutExpired) as e:
        return dict(cmd=args, rc=None, out="", err=str(e))

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def doctor():
    import importlib.metadata as md
    print("Python:",sys.version.split()[0])
    for name in ("PyYAML","Pillow","matplotlib"):
        try: print(name,md.version(name))
        except md.PackageNotFoundError: print(name,"未導入")
    for exe in ("ip","ping","iperf3","iw","ethtool"):
        print(exe, shutil.which(exe) or "未導入")
    for cmd in [["ip","-br","-4","addr"],["iw","dev"],["iperf3","--version"]]:
        r=call(cmd)
        print("$",*cmd); print(r["out"] or r["err"])
    print("確認のみ。通信テストや設定変更はしていません。")

def profile(key, path=None):
    import yaml
    path = path or BASE/"profiles.yaml"
    data=yaml.safe_load(path.read_text(encoding="utf-8"))
    require(isinstance(data, dict) and isinstance(data.get("profiles"), dict), "profiles.yaml の形式を確認してください")
    require(isinstance(data["profiles"].get(key), dict), key+" の構成がありません")
    p=dict(data["profiles"][key])
    for side in ("tx","rx"):
        ifname=p[side+"_if"]
        require(isinstance(ifname,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,14}",ifname) and ifname!="lo",
                side+"_if: 実機の測定用IF名を指定してください")
        try:
            addr=ipaddress.IPv4Address(str(p[side+"_ip"]))
        except ipaddress.AddressValueError as e:
            raise ValueError(side+"_ip: 実機の測定用IPv4を指定してください") from e
        p[side+"_ip"]=str(addr)
        require(any(addr in ipaddress.IPv4Network(net) for net in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")),
                "実験用のプライベートIPv4のみ使用可能です")
    require(p["tx_ip"]!=p["rx_ip"],"両端のIPが同じです")
    w=p.get("bandwidth_mhz")
    require(type(w) in (int,float) and w==1, "両構成で 1 MHz を実機にて確認してください")
    p.setdefault("ap_duty_window_s", 1)
    require(p["ap_duty_window_s"] == 1, "親機のDuty Windowは1秒を指定してください")
    if key == "s":
        p.setdefault("station_duty_window_s", 1)
        require(p["station_duty_window_s"] == 1, "BRのDuty Windowは1秒を指定してください")
    for item in ("site","tx_height_m","rx_height_m"):
        p[item]=data.get(item)
    return p

def route(p,side):
    local,remote,iface=p[side+"_ip"],p["rx_ip" if side=="tx" else "tx_ip"],p[side+"_if"]
    addr=call(["ip","-j","-4","addr","show","dev",iface])
    path=call(["ip","-j","-4","route","get",remote,"from",local])
    detail=dict(addr=addr,route=path,utc=stamp())
    try:
        require(addr["rc"]==0 and any(a["local"]==local for row in json.loads(addr["out"]) for a in row.get("addr_info",[])),
                "測定用IFに指定IPがありません")
        require(path["rc"]==0 and json.loads(path["out"])[0].get("dev")==iface,
                "指定した測定用IFを経由しません")
    except (ValueError,KeyError,IndexError,TypeError) as e:
        detail.update(ok=False,reason=str(e))
    else:
        detail["ok"]=True
    return detail

def config(p,key,mode,distance,folder):
    import yaml
    from common import load_config
    c=load_config(CORE/"config.yaml")
    tag=f"{mode}_{key}_{distance}m"
    shots=REPS.get(mode,0)
    c["server"].update(host=p["rx_ip"], port=8080, storage=str(RECEIVED),read_timeout_s=190)
    c["sender"].update(host=p["rx_ip"],port=8080,source_ip=p["tx_ip"],interface=p["tx_if"],
        enforce_route=True,max_retries=0,
        event_deadline_s=180 if mode=="edge" else 120)
    c["experiment"].update(trials=max(1,shots),results=str(folder),condition_id=tag,distance_m=distance,
        site=p.get("site"),tx_height_m=p.get("tx_height_m"),rx_height_m=p.get("rx_height_m"),
        environment=None,bandwidth_mhz=p["bandwidth_mhz"],notes=p.get("notes"))
    c["hardware"].update(module_model=p.get("label"))
    c["iperf"].update(duration_s=60,trials=1 if mode=="bench" else 3,timeout_s=120)
    c["radio"]["interval_s"]=1
    if p.get("image_protocol") == "ftp":
        from ftp_images import PORT
        c["server"]["port"]=PORT
        c["sender"].update(image_protocol="ftp",port=PORT,
                           manifest=str(CORE/"corpus_300KB"/"manifest.csv"))
    return c,shots

def endpoint_check():
    for cmd in ("ip","iperf3"):
        require(shutil.which(cmd),cmd+" がありません")
    r=call(["iperf3","--help"])
    require(r["rc"]==0 and "--get-server-output" in r["out"]+r["err"],"iperf3 の --get-server-output 対応を確認してください")

def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try: proc.wait(timeout=4)
        except sp.TimeoutExpired: proc.kill(); proc.wait()

def receive(p, existing_iperf=False):
    from server import Receiver
    endpoint_check()
    r=route(p,"rx")
    require(r["ok"],"受信側の送信元IP・返信経路を要確認: "+r.get("reason",""))
    cfg,_=config(p,"rx","rx",0,BASE)
    if p.get("image_protocol") == "ftp":
        from ftp_images import FTPReceiver as Receiver
    port=cfg["server"]["port"]
    label=f"{p.get('image_protocol','http').upper()}/{port}"
    srv=Receiver((p["rx_ip"],port),cfg["server"])
    try:
        if existing_iperf:
            print("画像受信待機:",p["rx_ip"],label,"TCP/5201は既存のiperf3を使用。",flush=True)
            srv.serve_forever()
            return
        tcp=sp.Popen(["iperf3","-s","-B",p["rx_ip"]])
        try:
            print("受信待機:",p["rx_ip"],"TCP/5201 +",label,"停止は Ctrl+C。",flush=True)
            srv.timeout=0.5
            while tcp.poll() is None: srv.handle_request()
            raise RuntimeError("iperf3 サーバーが停止。ポート重複・実機の設定を確認してください")
        finally: stop(tcp)
    finally: srv.server_close()

def valids(folder):
    values=[]
    for f in sorted(folder.glob("iperf_*/[0-9][0-9][0-9].json")):
        row=read(f)
        if row.get("returncode")!=0 or row.get("error"): continue
        bps=(row.get("receiver") or {}).get("bits_per_second")
        if isinstance(bps,(float,int)) and bps>=0: values.append(bps/1e6)
    return values

def link_evidence(p,key):
    if key == "s":
        from br_radio import sample
        return sample(p["tx_ip"])
    return call(["iw","dev",p["tx_if"],"link"])

def run(p,key,mode,d):
    import yaml
    from prepare_corpus import load_images
    from run_experiment import run as image_run
    if mode!="edge":
        endpoint_check()
        require(shutil.which("ping"),"ping がありません")
    folder=LOG/f"{stamp()}_{mode}_{key}_{d}m_{uuid.uuid4().hex[:6]}"
    c,shots=config(p,key,mode,d,folder)
    if c["sender"].get("image_protocol") == "ftp":
        from ftp_images import password
        password()
    folder.mkdir(parents=True,exist_ok=False)
    cfg=folder/"point.yaml"
    cfg.write_text(yaml.safe_dump(c,allow_unicode=True),encoding="utf-8")
    info=dict(profile=key,mode=mode,metres=d,parameters=p,started=stamp(),state="started",
        image_protocol=c["sender"].get("image_protocol","http"),
        image_planned=shots,tcp_planned=0 if mode=="edge" else c["iperf"]["trials"],
        tcp_duration_s=c["iperf"]["duration_s"], ping_planned=0 if mode=="edge" else 30,
        deadline_s=c["sender"]["event_deadline_s"] if shots else None)
    print("記録先:",folder,flush=True)
    state=folder/"point.json"
    put(state,info)
    try:
        path=route(p,"tx")
        put(folder/"route_before.json",path)
        if not path["ok"]:
            info.update(state="route_failed",reason=path.get("reason"))
            print("経路不一致。送信なし:",path.get("reason"))
            return 2
        put(folder/"link_before.json",link_evidence(p,key))
        if shots:
            imgs=load_images(c["sender"]["manifest"],c["sender"]["image_ids"])
            require(len(imgs)==3,"JPEG は3枚を指定してください")
        if mode!="edge":
            ping=call(["ping","-4","-n","-I",p["tx_ip"],"-c","30","-s","56","-W","1",p["rx_ip"]],70)
            put(folder/"ping.json",ping)
            match=re.search(r"(\d+) packets transmitted, (\d+) (?:packets )?received",ping["out"])
            if match: info.update(ping_sent=int(match[1]),ping_recv=int(match[2]))
            print(ping["out"] or ping["err"],flush=True)
            info.update(state="tcp_running",tcp_start=stamp())
            put(state,info)
            if key == "b":
                command=[PY,str(CORE/"collect_radio.py"),"--config",str(cfg),"--samples","0"]
            else:
                command=[PY,str(BASE/"br_radio.py"),"--source",p["tx_ip"],"--samples","0"]
            sample=sp.Popen(command+["--output",str(folder/"radio_tcp.jsonl")])
            try:
                sp.run([PY,str(CORE/"run_iperf.py"),"--config",str(cfg)],check=True)
            finally:
                if sample is not None: stop(sample)
            values=valids(folder)
            info.update(tcp_end=stamp(),tcp_ok=len(values),tcp_Mbps=values)
            print("TCP 受信側 Mbps:",values,flush=True)
            put(state,info)
        if shots:
            info.update(state="images_running")
            put(state,info)
            run_folder=image_run(cfg)
            from analyze import reconcile
            trials=reconcile(run_folder)
            info["acks"]=sum(bool(t.get("ack_received")) for t in trials)
            print(f'期限内ACK: {info["acks"]}/{len(trials)}',flush=True)
        after=route(p,"tx")
        put(folder/"route_after.json",after)
        put(folder/"link_after.json",link_evidence(p,key))
        info["state"]="finished" if after["ok"] else "route_changed"
        if shots and (len(trials)<shots or any(t["status"] in ("interrupted","interrupted_unknown") for t in trials)):
            info["state"]="partial"
        if mode=="bench" and info["state"]=="finished" and (info.get("ping_recv",0)<1 or info.get("tcp_ok",0)!=1 or info.get("acks",0)!=1):
            info["state"]="bench_needs_review"
        print("処理終了:",info["state"],"。成功数は report で確認。経路・無線の記録も確認してください。")
        return 0 if info["state"]=="finished" else 2
    except KeyboardInterrupt:
        info.update(state="interrupted")
        raise
    except Exception as e:
        info.update(state="setup_or_execution_error",reason=str(e))
        raise
    finally:
        info.update(ended=stamp())
        put(state,info)

def radio_stats(folder, item):
    p = item.get("parameters", {})
    item.update(tcp_method="iperf3", tcp_duration_s=item.get("tcp_duration_s",10),
                **{k:p.get(k) for k in ("site","tx_height_m","rx_height_m","bandwidth_mhz",
                                        "ap_duty_window_s","station_duty_window_s","notes")})
    ping = folder/"ping.json"
    if ping.exists():
        raw = read(ping).get("out","")
        match = re.search(r"(?:rtt|round-trip).*?=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)", raw)
        if match:
            item.update(zip(("ping_min_ms","ping_avg_ms","ping_max_ms","ping_mdev_ms"),match.groups()))
    samples = []
    radio = folder/"radio_tcp.jsonl"
    if radio.exists():
        for line in radio.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item["profile"] == "s":
                value=row.get("rssi_dbm")
                if row.get("source")=="BR-100AH" and type(value) in (int,float) and -150<=value<0:
                    samples.append(value)
                continue
            raw = row.get("raw",{})
            values = re.findall(r"^\s*signal:\s*(-?\d+)(?:\s+\[[^\]]*\])?\s*dBm",raw.get("stdout") or "",re.M)
            if raw.get("returncode") == 0 and len(values)==1 and -150 <= int(values[0]) < 0:
                samples.append(int(values[0]))
    item["station_rssi_n"]=len(samples)
    if samples:
        item["station_rssi_median_dbm"]=statistics.median(samples)


def report(snapshot, esp=None, ap_rssi=None):
    from analyze import reconcile,summarize
    from plots import generate, read_ap
    if snapshot: require(snapshot.is_dir(),"完全な受信スナップショットを指定してください")
    files=sorted(LOG.glob("*/point.json"))
    require(files or esp,"集計対象の logs フォルダまたは --esp を指定してください")
    manual=read_ap(ap_rssi, {p.parent.name for p in files})
    esp_rows=[]
    if esp:
        import esp_receiver
        with esp_receiver.report(esp).open(encoding="utf-8-sig",newline="") as f:
            esp_rows=list(csv.DictReader(f))
    out=RESULTS/("summary_"+stamp()+".csv")
    RESULTS.mkdir(parents=True,exist_ok=True)
    columns="point mode profile metres state ping_sent ping_recv ping_loss_pct tcp_planned tcp_n tcp_median_Mbps tcp_all_Mbps image_planned image_n ack_n stored3_n stored3_noack_n median_ack_s deadline_s reason".split()
    columns+="site tx_height_m rx_height_m bandwidth_mhz ap_duty_window_s station_duty_window_s notes ping_planned ping_min_ms ping_avg_ms ping_max_ms ping_mdev_ms tcp_method tcp_duration_s tcp_attempts ack_pct unfinished ap_rssi_n ap_rssi_median_dbm station_rssi_n station_rssi_median_dbm esp_rssi_n esp_rssi_median_dbm".split()
    columns.append("image_protocol")
    with out.open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=columns,extrasaction="ignore")
        w.writeheader()
        for path in files:
            item=read(path); folder=path.parent
            item.setdefault("image_protocol","http")
            radio_stats(folder,item)
            samples=manual.get(folder.name,[])
            item["ap_rssi_n"]=len(samples)
            if samples: item["ap_rssi_median_dbm"]=statistics.median(samples)
            item["tcp_attempts"]=len(list(folder.glob("iperf_*/[0-9][0-9][0-9].json")))
            vals=valids(folder)
            rows=[r for run in folder.glob("run_*") if (run/"jobs").is_dir() for r in reconcile(run,snapshot)
                  if r.get("status")!="route_or_setup_failed"]
            item.update(point=folder.name,tcp_n=len(vals),tcp_all_Mbps=";".join(f"{a:.5f}" for a in vals),
                        image_n=len(rows))
            if item.get("ping_sent"):item["ping_loss_pct"]=round(100*(1-item["ping_recv"]/item["ping_sent"]),2)
            if vals:item["tcp_median_Mbps"]=round(statistics.median(vals),6)
            if rows:
                s=summarize(rows)
                item["ack_pct"]=round(100*s["ack_successes"]/len(rows),2)
                item["unfinished"]=sum(t.get("status","").startswith("interrupted") for t in rows)
                item.update(ack_n=s["ack_successes"],stored3_n=s["server_complete_events"],
                            stored3_noack_n=s["ack_lost_after_storage"])
                if s["median_complete_ms"] is not None: item["median_ack_s"]=round(s["median_complete_ms"]/1000,4)
            w.writerow(item)
        w.writerows(esp_rows)
    print(out)
    generate(out)
    return out

def main():
    parser=argparse.ArgumentParser(description="Wi-Fi HaLow 1 MHz・共通silex親機の2構成測定。通信設定は変更しません。")
    parser.add_argument("--profiles",type=Path,help="機器設定ファイル。既定: このスクリプトと同じ場所の profiles.yaml")
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("doctor",help="読取専用。送受信なし")
    rep=sub.add_parser("report",help="送信ログを集計")
    rep.add_argument("--received",type=Path)
    rep.add_argument("--esp",type=Path,help="ESPのSDから回収したesp24.csv")
    rep.add_argument("--ap-rssi",type=Path,help="親機側の手動記録CSV")
    for mode in ("rx","plan")+MODES:
        q=sub.add_parser(mode)
        q.add_argument("profile",choices=PROFILES)
        q.add_argument("--ftp",action="store_true",help="FTP/2121で画像を転送")
        if mode!="rx":q.add_argument("metres",type=int)
        else:q.add_argument("--existing-iperf",action="store_true",help="既に5201で稼働するiperf3を使う")
    a=parser.parse_args()
    if a.command=="doctor": return doctor()
    if a.command=="report":
        report(a.received,a.esp,a.ap_rssi)
        return
    p=profile(a.profile,a.profiles)
    if a.ftp:
        p["image_protocol"]="ftp"
    if a.command=="rx":return receive(p,a.existing_iperf)
    require(1<=a.metres<=1000,"距離は 1～1000 m の整数を指定してください")
    if a.command=="plan":
        for mode in MODES:
            c,n=config(p,a.profile,mode,a.metres,LOG)
            print(mode,p["tx_if"],p["tx_ip"],"→",p["rx_ip"],p["rx_if"],
                  "pingなし・TCPなし" if mode=="edge" else f'ping 30回 TCP {c["iperf"]["duration_s"]}秒×{c["iperf"]["trials"]}回',"画像試行数",n)
        return
    return run(p,a.profile,a.command,a.metres)

if __name__=="__main__":
    try: sys.exit(main())
    except KeyboardInterrupt: print("停止しました。"); sys.exit(130)
    except Exception as e: print("ERROR:",e,file=sys.stderr); sys.exit(2)
