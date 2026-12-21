"""Run from a Windows console. OpenSSH handles interactive authentication."""
import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import sys

PACKAGE = Path(__file__).parent / "results" / "halow_field_v2_60s.zip"
SHA = "e8d6b53b9bee6fdde0c650443962a83255c51f61ee6c6406bcc7401e66ed92f6"


def install(expected, digest):
    import hashlib, io, os, shutil, socket, subprocess, sys, tempfile, zipfile
    from pathlib import Path
    if socket.gethostname().split(".")[0].lower() != expected.lower():
        sys.exit("Wrong host: " + socket.gethostname())
    data = sys.stdin.buffer.read()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit("Transfer checksum mismatch")
    home = Path.home()
    root = home / "halow_experiment"
    if root.is_symlink():
        sys.exit("Refusing to update a symlink")
    backup = None
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            path = home / name
            if root not in path.parents or path.resolve() != path:
                sys.exit("Unexpected path: " + name)
        for name in archive.namelist():
            path = home / name
            body = archive.read(name)
            if path.exists():
                if path.read_bytes() == body:
                    continue
                if path.suffix == ".yaml":
                    print("Preserved", name)
                    continue
                if backup is None:
                    backup = Path(tempfile.mkdtemp(prefix="halow_backup_",dir=home))
                    print("Backup:", backup, flush=True)
                dest = backup / path.relative_to(root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
                tmp.write(body)
            os.replace(tmp.name, path)
            if path.read_bytes() != body:
                sys.exit("Write error: " + name)
    print("Files verified:", expected, root, flush=True)
    py = root / ".venv/bin/python"
    if not py.exists():
        py = sys.executable
    subprocess.run([str(py), "field_v2/field.py", "doctor"], cwd=root,check=True)
    check = "import yaml, PIL.Image"
    if expected == "wifi24-rx" and (root/"pyyaml-pure-6.0.3.zip").exists():
        if subprocess.run([str(py),"-c","import yaml"],cwd=root,stderr=subprocess.DEVNULL).returncode:
            launcher = root/"field-python"
            script = '#!/bin/sh\nexport PYTHONPATH="$HOME/halow_experiment/pyyaml-pure-6.0.3.zip"\nexec /usr/bin/python3 "$@"\n'
            if not launcher.exists() and not launcher.is_symlink():
                launcher.write_text(script)
                launcher.chmod(0o700)
            if not launcher.is_symlink() and launcher.read_text()==script:
                py = launcher
    if subprocess.run([str(py), "-c", check], cwd=root).returncode:
        if not (root/".venv").exists():
            subprocess.run([sys.executable,"-m","venv","--system-site-packages",".venv"],cwd=root,check=True)
        py = root / ".venv/bin/python"
        if not py.exists():
            sys.exit("Incomplete virtual environment")
        if subprocess.run([str(py), "-c", check], cwd=root).returncode:
            subprocess.run([str(py),"-m","pip","install","--timeout","10","--retries","1",
                            "--only-binary=:all:","PyYAML>=6,<7","Pillow>=10,<13"],cwd=root,check=True)
    print("Runtime",py,flush=True)
    subprocess.run([str(py), "-c", check], cwd=root,check=True)
    if expected == "wifi24-rx":
        print("Ethernet:",subprocess.getoutput("ip -br -4 addr show dev eth0"),flush=True)
        subprocess.run([str(py),"esp_receiver.py","--help"],cwd=root/"field_v2",check=True)
        subprocess.run([str(py),"-m","unittest","test_esp24","test_field.FieldTests.test_jpeg_round_trip_verifies_bytes_and_ack"],
                       cwd=root/"field_v2",check=True)
        print("ESP checks passed",flush=True)
        return
    if expected in ("halow-s","ec-test"):
        print("Image inputs:",[n for n in ("day.jpg","night.jpg","vegetation.jpg","manifest.csv")
                               if (root/"corpus"/n).is_file()],flush=True)
    for profile in ("s","b"):
        subprocess.run([str(py),"field_v2/field.py","--profiles","field_v2/profiles.lab.yaml",
                        "plan",profile,"100"],cwd=root,check=True)


def offline(expected, digest):
    import hashlib, os, socket, sys, subprocess
    from pathlib import Path
    if socket.gethostname().split(".")[0] != expected:
        sys.exit("Unexpected hostname")
    data = sys.stdin.buffer.read()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit("Unexpected archive")
    root = Path.home() / "halow_experiment"
    if root.is_symlink() or not (root/"field_v2/field.py").is_file():
        sys.exit("Check install directory")
    os.chdir(root)
    archive = root/"pyyaml-pure-6.0.3.zip"
    launcher = root/"field-python"
    for path,body in [(archive,data),(launcher,b'#!/bin/sh\nexport PYTHONPATH="$HOME/halow_experiment/pyyaml-pure-6.0.3.zip"\nexec /usr/bin/python3 "$@"\n')]:
        if path.is_symlink():
            sys.exit("Unexpected symlink")
        if not path.exists():
            with path.open("xb") as f:
                f.write(body)
        if path.read_bytes()!=body:
            sys.exit("Existing file differs: "+str(path))
    launcher.chmod(0o700)
    subprocess.run([str(launcher), "-c", "import yaml,PIL.Image; print('Runtime', yaml.__version__,PIL.__version__)"],check=True)
    subprocess.run([str(launcher),"field_v2/field.py","--profiles","field_v2/profiles.lab.yaml","plan","b","100"],check=True)
    print("Image inputs:",[n for n in ("day.jpg","night.jpg","vegetation.jpg","manifest.csv")
                           if (root/"corpus"/n).is_file()])
    print("Files verified: offline plan",expected)


def update_br(expected, digest):
    import hashlib, io, json, os, shutil, socket, subprocess, sys, tempfile, zipfile
    from pathlib import Path
    if socket.gethostname().split(".")[0] != expected:
        sys.exit("Unexpected host")
    root = Path.home() / "halow_experiment" / "field_v2"
    if root.resolve() != root or not (root/"field.py").is_file():
        sys.exit("Expected existing installation")
    data = sys.stdin.buffer.read()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit("Transfer checksum mismatch")
    names = ("br_radio.py", "field.py")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {name: archive.read(name) for name in names}
    backup = None
    changed = []
    for name, body in files.items():
        compile(body, name, "exec")
        path = root/name
        if path.is_symlink():
            sys.exit("Unexpected symlink")
        if path.exists():
            if path.read_bytes() == body:
                continue
            if backup is None:
                backup = Path(tempfile.mkdtemp(prefix="halow_backup_", dir=Path.home()))
                print("Backup:", backup, flush=True)
            shutil.copy2(path, backup/name)
        changed.append(name)
    for name in changed:
        with tempfile.NamedTemporaryFile(dir=root,delete=False) as tmp:
            tmp.write(files[name])
        os.replace(tmp.name,root/name)
    for name in names:
        if (root/name).read_bytes() != files[name]:
            sys.exit("Write error: "+name)
    print("Files verified:", expected, root, names, flush=True)
    subprocess.run([sys.executable,"field.py","--help"],cwd=root,stdout=subprocess.DEVNULL,check=True)
    result = subprocess.check_output([sys.executable,"br_radio.py","--samples","3"],cwd=root)
    print(result.decode(),flush=True)
    if not any(json.loads(line)["rssi_dbm"] is not None for line in result.splitlines()):
        sys.exit("Installed, but no live RSSI")


def deploy(host, target, log=None, local_yaml=False, br=False):
    import inspect
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]*",host) or not re.fullmatch(
            r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.:%_-]*",target):
        raise ValueError("Expected hostname and user@address")
    package, checksum, handler = PACKAGE, SHA, install
    if local_yaml:
        package = PACKAGE.parent/"pyyaml-pure-6.0.3.zip"
        checksum = "8fd40ee024fd4cd63082dce38abbe8915ae0f19df0b78223d8a7ef6a1a48056b"
        handler = offline
    if br:
        import io, zipfile
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle,"w") as z:
            for name in ("br_radio.py","field.py"):
                z.write(Path(__file__).parent/"field_v2"/name,name)
        data = bundle.getvalue()
        checksum = hashlib.sha256(data).hexdigest()
        handler = update_br
    else:
        data = package.read_bytes()
    if hashlib.sha256(data).hexdigest() != checksum:
        sys.exit("Local package has changed")
    if host == "wifi24-rx":
        import io, zipfile
        yaml_zip = (PACKAGE.parent/"pyyaml-pure-6.0.3.zip").read_bytes()
        if hashlib.sha256(yaml_zip).hexdigest() != "8fd40ee024fd4cd63082dce38abbe8915ae0f19df0b78223d8a7ef6a1a48056b":
            sys.exit("PyYAML archive changed")
        bundle = io.BytesIO(data)
        with zipfile.ZipFile(bundle,"a") as z:
            z.writestr("halow_experiment/pyyaml-pure-6.0.3.zip",yaml_zip)
        data = bundle.getvalue()
        checksum = hashlib.sha256(data).hexdigest()
    code = inspect.getsource(handler) + f"\n{handler.__name__}({host!r},{checksum!r})"
    source = code.encode()
    cmd = f"python3 -c 'import sys;exec(sys.stdin.buffer.read({len(source)}))'"
    print(f"Deploying to {host} via {target}",flush=True)
    proc = subprocess.run(["ssh","-T","-o","ConnectTimeout=8","-o","StrictHostKeyChecking=yes" if br else "StrictHostKeyChecking=ask",
                           target, cmd], input=source+data,stdout=subprocess.PIPE)
    output = proc.stdout.decode("utf-8","replace")
    print(output.encode(sys.stdout.encoding,"replace").decode(sys.stdout.encoding))
    if log:
        for line in output.splitlines():
            if line.startswith(("Files verified:", "Runtime ", "Python:", "Image inputs:", "PyYAML ",
                                "Pillow ", "matplotlib ", "iperf3 ", "ping ", "Backup:", "Ethernet:", "ESP checks")):
                print(line,file=log,flush=True)
    return proc.returncode


def lab():
    import datetime
    targets = {"es-test":"slab@172.21.176.136", "ec-test":"slab@169.254.160.79",
               "halow-s":"slab@172.21.176.128"}
    if "--senders" in sys.argv:
        del targets["es-test"]
    if "--beat-offline" in sys.argv:
        targets={"ec-test":targets["ec-test"]}
    if "--wifi24" in sys.argv:
        targets={"wifi24-rx":"slab@wifi24-rx.local"}
    log = PACKAGE.parent / datetime.datetime.now().strftime("deploy-%Y%m%d-%H%M%S.txt")
    print("Check new host fingerprints before accepting. Use only the local SSH password prompt.")
    with log.open("x", encoding="utf-8") as f:
        for name, address in targets.items():
            print(name, "started",file=f,flush=True)
            status = deploy(name,address,f,"--beat-offline" in sys.argv)
            print(name, "exit",status,file=f,flush=True)
            print(name, "exit",status)
    print("Finished. Exit 0 means files and plan checks passed.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--br"]:
        sys.exit(deploy("halow-s","slab@172.21.176.128",br=True))
    if sys.argv[1:] in (["--lab"],["--senders"],["--beat-offline"],["--wifi24"]):
        lab()
        sys.exit()
    parser = argparse.ArgumentParser()
    parser.add_argument("hostname")
    parser.add_argument("target")
    args = parser.parse_args()
    sys.exit(deploy(args.hostname,args.target))
