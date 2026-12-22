"""Update the lab Pis over SSH, including the offline FTP runtime."""
import hashlib
import importlib.metadata
import inspect
import io
from pathlib import Path
import secrets
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
HOSTS = {"es-test": "172.21.176.136", "halow-s": "172.21.176.128",
         "ec-test": "169.254.160.79", "wifi24-rx": "wifi24-rx.local"}


def install(host, checksum):
    import hashlib, io, os, shutil, socket, subprocess, sys, tempfile, zipfile
    from pathlib import Path
    root = Path.home() / "halow_experiment"
    if socket.gethostname().split(".")[0] != host or root.resolve() != root or not (root/"config.yaml").is_file():
        sys.exit("Wrong host or missing installation")
    data = sys.stdin.buffer.read()
    if hashlib.sha256(data).hexdigest() != checksum:
        sys.exit("Transfer failed")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries = {root/name: z.read(name) for name in z.namelist()}
    credential = Path.home()/".config/halow_experiment/ftp_password"
    entries[credential] = entries.pop(root/"credential")
    changed = []
    for path, body in entries.items():
        if path.resolve() != path or (path != credential and root not in path.parents):
            sys.exit("Unexpected destination")
        if path.suffix == ".py":
            compile(body, str(path), "exec")
        if path.exists():
            if path.read_bytes() == body:
                continue
            if path == credential or "corpus_300KB" in path.parts:
                sys.exit("Existing local file differs: " + str(path))
        changed.append(path)
    py = next((str(p) for p in (root/"field-python",root/".venv/bin/python") if p.is_file()),sys.executable)
    backup = None
    written = []
    try:
        for path in changed:
            if path.exists():
                if not backup:
                    backup = Path(tempfile.mkdtemp(prefix="halow_ftp_backup_",dir=Path.home()))
                    print("Backup",backup,flush=True)
                dest = backup/path.relative_to(root)
                dest.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(path,dest)
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
                tmp.write(entries[path])
            os.replace(tmp.name,path)
            written.append(path)
        if any(p.read_bytes()!=b for p,b in entries.items()):
            raise RuntimeError("File mismatch")
        check = "import ftp_images, sender, yaml; ftp_images.password()"
        if host in ("es-test","wifi24-rx"):
            check += """
import tempfile
with tempfile.TemporaryDirectory() as d:
    with ftp_images.FTPReceiver(('127.0.0.1',0),dict(storage=d,max_image_bytes=1000000)) as srv:
        srv.timeout=0.01
        srv.handle_request()
"""
        else:
            check += """
from prepare_corpus import load_images
assert [x['bytes'] for x in load_images('corpus_300KB/manifest.csv',['day','night','vegetation'])]==[300000]*3
"""
        subprocess.run([py,"-c",check],cwd=root,check=True)
        program = "esp_receiver.py" if host=="wifi24-rx" else "field.py"
        subprocess.run([py,"field_v2/"+program,"--help"],cwd=root,check=True,stdout=subprocess.DEVNULL)
        print("Verified",host,py,flush=True)
    except BaseException:
        for path in reversed(written):
            old = backup/path.relative_to(root) if backup and path != credential else None
            if old and old.exists():
                shutil.copy2(old,path)
            else:
                path.unlink()
        raise


def runtime():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        for package in ("pyftpdlib","pyasyncore","pyasynchat"):
            for f in importlib.metadata.files(package):
                if f.suffix == ".py" or "LICENSE" in f.name:
                    z.write(f.locate(),str(f))
    return buf.getvalue()


def deploy(host):
    esp = host == "wifi24-rx"
    secret = ROOT/".ftp-local"/("esp_password" if esp else "halow_password")
    secret.parent.mkdir(mode=0o700,exist_ok=True)
    if not secret.exists():
        with secret.open("x",encoding="ascii") as f:
            f.write(secrets.token_hex(16))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.write(secret,"credential")
        names = ["ftp_images.py","sender.py","field_v2/field.py","field_v2/br_radio.py"]
        if esp:
            names.append("field_v2/esp_receiver.py")
        if host in ("es-test","wifi24-rx"):
            z.writestr("ftp_runtime.zip",runtime())
        else:
            names.extend("corpus_300KB/"+n for n in ("day.jpg","night.jpg","vegetation.jpg","manifest.csv"))
        for name in names:
            z.write(ROOT/name,name)
    data = buf.getvalue()
    checksum = hashlib.sha256(data).hexdigest()
    code = (inspect.getsource(install)+f"\ninstall({host!r},{checksum!r})").encode()
    cmd = f"python3 -c 'import sys;exec(sys.stdin.buffer.read({len(code)}))'"
    print("SSH",host,flush=True)
    return subprocess.run(["ssh","-T","-o","StrictHostKeyChecking=yes","-o","ConnectTimeout=7",
                           "slab@"+HOSTS[host],cmd],input=code+data).returncode


if __name__ == "__main__":
    targets = sys.argv[1:] or list(HOSTS)
    failed = [host for host in targets if host not in HOSTS or deploy(host)]
    if failed:
        sys.exit("Failed: " + ", ".join(failed))
