"""Run two non-overlapping indoor bench tests from a Windows SSH console."""
import argparse
import base64
import datetime
import inspect
import io
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile


def remote():
    import base64, io, json, os, socket, subprocess, sys, threading, time, hashlib, zipfile
    from pathlib import Path
    args=json.loads(sys.stdin.readline())
    key=args["key"]
    if socket.gethostname().split(".")[0]!=args["host"]:
        raise RuntimeError("Unexpected hostname")
    os.chdir(Path.home()/"halow_experiment")
    os.environ["PATH"] += ":/usr/sbin:/sbin"
    print("CLOCK?",flush=True)
    now=float(sys.stdin.readline())
    drift=now-time.time()
    if key=="b" and 2 < drift < 604800:
        subprocess.run(["sudo","-n","date","-u","-s","@"+str(now)],check=True)
    print("CLOCK offset seconds before and after",round(drift,3),round(now-time.time(),3))
    if abs(now-time.time())>2:
        raise RuntimeError("Check clock before measuring")
    sys.path.insert(0,str(Path("field_v2").resolve()))
    import field
    from prepare_corpus import prepare
    from server import Receiver
    if args["ftp"]:
        from ftp_images import FTPReceiver as Receiver
    folder=Path("results/indoor")/args["run"]
    folder.mkdir(parents=True,exist_ok=False)
    field.LOG=folder.resolve()/"logs"
    field.RECEIVED=folder.resolve()/"received"
    if key=="s":
        # Use the new collector for this session without replacing installed code.
        scripts=folder.resolve()/"station_tools"
        scripts.mkdir()
        for name in ("field.py","br_radio.py"):
            (scripts/name).write_bytes(base64.b64decode(args[name],validate=True))
        sys.path.insert(0,str(scripts))
        import importlib.util
        spec=importlib.util.spec_from_file_location("station_field",scripts/"field.py")
        updated=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(updated)
        updated.CORE,updated.LOG,updated.RECEIVED=field.CORE,field.LOG,field.RECEIVED
        field=updated
    def config_for(code):
        p=field.profile(code,Path("field_v2/profiles.lab.yaml"))
        if args["ftp"]:
            p["image_protocol"]="ftp"
        p.update(site="indoor",notes=f"KD6 0011 frames 1-3; {args['kb']*1000} bytes each")
        return p
    def archive():
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
            for f in folder.rglob("*"):
                if f.is_file() and not f.is_symlink():
                    z.write(f,f.relative_to(folder))
        print("ZIP",base64.b64encode(buf.getvalue()).decode())
    field.endpoint_check()
    if key=="rx":
        for code in ("s","b"):
            r=field.route(config_for(code),"rx")
            field.put(folder/("route_"+code+".json"),r)
            if not r["ok"]: raise RuntimeError(r["reason"])
        p=config_for("s")
        addr=p["rx_ip"]
        cfg,_=field.config(p,"rx","rx",0,folder)
        existing=subprocess.check_output(["ss","-H","-ltn","sport = :5201"],text=True)
        tcp=None
        with Receiver((addr,cfg["server"]["port"]),cfg["server"]) as images_rx:
            try:
                if not existing.strip():
                    tcp=subprocess.Popen(["iperf3","-s","-B",addr],stdout=subprocess.DEVNULL)
                    time.sleep(1)
                    if tcp.poll() is not None: raise RuntimeError("iperf startup failed")
                worker=threading.Thread(target=images_rx.serve_forever,daemon=True)
                worker.start()
                print("READY",addr,"existing TCP listener" if existing.strip() else "temporary iperf3")
                sys.stdin.readline()
                images_rx.shutdown()
                worker.join()
            finally:
                if tcp and tcp.poll() is None: field.stop(tcp)
        archive()
        return
    p=config_for(key)
    route=field.route(p,"tx")
    print("ROUTE",p["tx_ip"],route["ok"],route.get("reason",""))
    if not route["ok"]:
        print(subprocess.getoutput("ip -br -4 addr"))
        raise RuntimeError("Measurement interface not ready")
    corpus=Path("corpus_300KB" if args["kb"]==300 else "corpus")
    corpus.mkdir(exist_ok=True)
    update=base64.b64decode(args["radio"])
    module=Path("collect_radio.py")
    if module.is_symlink() or corpus.is_symlink():
        raise RuntimeError("Unexpected symlink")
    if module.read_bytes()!=update:
        if hashlib.sha256(module.read_bytes()).hexdigest()!=args["original_hash"]:
            raise RuntimeError("Unexpected collect_radio.py version")
        (folder/("old_radio_"+key+".py")).write_bytes(module.read_bytes())
        staging=folder/"update.tmp"
        staging.write_bytes(update)
        staging.replace(module)
    inputs={}
    for name in ("day","night","vegetation"):
        data=base64.b64decode(args["images"][name],validate=True)
        if len(data)!=args["kb"]*1000:
            raise ValueError("Unexpected JPEG size")
        inputs[name+".jpg"]=data
    inputs["manifest.csv"]=base64.b64decode(args["manifest"])
    for name,data in inputs.items():
        path=corpus/name
        if path.is_symlink() or (path.exists() and path.read_bytes()!=data):
            raise RuntimeError("Refusing to replace "+name)
    for name,data in inputs.items():
        if not (corpus/name).exists():
            with (corpus/name).open("xb") as f:
                f.write(data)
    from prepare_corpus import load_images
    print("JPEG bytes",[x["bytes"] for x in load_images(corpus/"manifest.csv",["day","night","vegetation"])])
    if key=="b":
        import collect_radio
        sample=collect_radio.sample(p["tx_if"])
        field.put(folder/"station_check.json",sample)
        print("RSSI",[line.strip() for line in (sample["raw"]["stdout"] or "").splitlines()
                      if line.strip().startswith("signal:")])
    elif key=="s":
        import br_radio
        print("RSSI",br_radio.sample(p["tx_ip"]))
    original=field.config
    def bench_config(*a):
        c,n=original(*a)
        c["sender"]["manifest"]=str((corpus/"manifest.csv").resolve())
        c["sender"]["device_id"]="bench_"+key
        return c,n
    field.config=bench_config
    print("READY",key)
    if sys.stdin.readline().strip()!="GO": return
    try:
        result=field.run(p,key,"bench",1)
    finally:
        archive()
    sys.exit(result)


ROOT=Path(__file__).resolve().parent
HOSTS={"rx":("es-test","172.21.176.136"),"s":("halow-s","172.21.176.128"),
       "b":("ec-test","169.254.160.79")}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--kb",type=int,choices=(200,300),default=300)
    parser.add_argument("--ftp", action="store_true", help="Use FTP for JPEG uploads")
    options=parser.parse_args()
    kb=options.kb
    run=datetime.datetime.now().strftime(f"bench_%Y%m%d_%H%M%S_{kb}KB")
    if options.ftp:
        run += "_ftp"
    out=ROOT/"results"/run
    out.mkdir()
    corpus=ROOT/("corpus_300KB" if kb==300 else "corpus")
    images={k:base64.b64encode((corpus/(k+".jpg")).read_bytes()).decode()
            for k in ("day","night","vegetation")}
    source=(inspect.getsource(remote)+"\ntry:\n remote()\nexcept Exception:\n import sys,traceback\n traceback.print_exc(file=sys.stdout)\n sys.exit(1)\n").encode()
    processes={}
    def log(*args):
        with (out/"session.txt").open("a",encoding="utf8") as f:
            print(*args,file=f)
        print(*args,flush=True)
    def read(key,until_ready=False):
        proc=processes[key]
        for line in proc.stdout:
            if line.startswith(b"ZIP "):
                with zipfile.ZipFile(io.BytesIO(base64.b64decode(line[4:]))) as z:
                    for name in z.namelist():
                        if out.resolve() not in (out/name).resolve().parents or (out/name).exists():
                            raise ValueError(name)
                    z.extractall(out)
                log(key,"logs collected")
                continue
            log(key,line.decode("utf8","replace").rstrip())
            if line.strip()==b"CLOCK?":
                proc.stdin.write(f"{time.time():.6f}\n".encode())
                proc.stdin.flush()
            if until_ready and line.startswith(b"READY "):return True
        log(key,"exit",proc.wait())
        return False
    def connect(key):
        host,addr=HOSTS[key]
        log("Login:",host,addr)
        py="./field-python" if key=="b" else "python3"
        cmd=f"cd ~/halow_experiment && {py} -u -c 'import sys;exec(sys.stdin.buffer.read({len(source)}))'"
        proc=subprocess.Popen(["ssh","-T","-o","ConnectTimeout=8","-o","StrictHostKeyChecking=yes",
            "slab@"+addr,cmd],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        processes[key]=proc
        packet=dict(key=key,host=host,run=run,kb=kb,ftp=options.ftp,images=images if key!="rx" else {})
        if key=="s":
            for name in ("field.py","br_radio.py"):
                packet[name]=base64.b64encode((ROOT/"field_v2"/name).read_bytes()).decode()
        if key!="rx":
            import hashlib
            with zipfile.ZipFile(ROOT/"results/halow_field_v2_60s.zip") as z:
                packet["original_hash"]=hashlib.sha256(z.read("halow_experiment/collect_radio.py")).hexdigest()
            packet["radio"]=base64.b64encode((ROOT/"collect_radio.py").read_bytes()).decode()
            packet["manifest"]=base64.b64encode((corpus/"manifest.csv").read_bytes()).decode()
        try:
            proc.stdin.write(source+json.dumps(packet).encode()+b"\n")
            proc.stdin.flush()
        except BrokenPipeError:
            pass
        return read(key,True)
    try:
        if not connect("rx"): return
        ready=[k for k in ("s","b") if connect(k)]
        for k in ready:
            log("Starting",k)
            processes[k].stdin.write(b"GO\n")
            processes[k].stdin.flush()
            read(k)
    finally:
        for k,proc in reversed(list(processes.items())):
            if proc.poll() is None:
                proc.stdin.close()
                read(k)
    if (out/"logs").exists():
        sys.path.insert(0,str(ROOT/"field_v2"))
        import field
        field.LOG=out/"logs"
        field.RESULTS=out
        field.report(out/"received" if (out/"received").is_dir() else None)
    log("Finished",run)


if __name__=="__main__":
    main()
