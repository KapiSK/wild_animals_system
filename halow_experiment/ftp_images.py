"""Passive FTP for the three-image field experiment."""
import os
import re
import time
import threading
from pathlib import Path

from common import append_json, digest, identifier, utc

PORT = 2121
USER = "field"


class FTPReceiver:
    """Run the FTP event loop with the same lifecycle as the HTTP receiver."""
    timeout = 0.5

    def __init__(self, address, settings):
        host, port = address
        self.server = receiver(host, dict(settings, port=port))
        self.stop = threading.Event()

    def handle_request(self):
        self.server.ioloop.loop(timeout=self.timeout, blocking=False)

    def serve_forever(self):
        while not self.stop.is_set():
            self.handle_request()

    def shutdown(self):
        self.stop.set()

    def server_close(self):
        self.server.close_all()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.server_close()


def password():
    value = os.getenv("FIELD_FTP_PASSWORD")
    if not value:
        path = Path.home() / ".config/halow_experiment/ftp_password"
        if path.is_file():
            value = path.read_text(encoding="utf-8").strip()
    if not value or not re.fullmatch(r"[!-~]{12,96}", value):
        raise ValueError("Set FIELD_FTP_PASSWORD (12-96 printable ASCII characters without spaces)")
    return value


def send_images(pipe, settings, job):
    from ftplib import FTP

    device = identifier(job["device_id"])
    cycle = identifier(job["cycle_id"])
    if [im["index"] for im in job["images"]] != [1, 2, 3]:
        raise ValueError("Expected three images")
    secret = password()
    with FTP() as ftp:
        ftp.connect(settings["host"], settings["port"], timeout=settings["connect_timeout_s"],
                    source_address=(settings["source_ip"], 0))
        ftp.timeout = settings["event_deadline_s"]
        ftp.sock.settimeout(ftp.timeout)
        ftp.login(USER, secret)
        for im in job["images"]:
            name = f"{device}.{cycle}.{im['index']}.{im['bytes']}.{im['sha256']}.jpg"
            with open(im["path"], "rb") as src:
                ftp.storbinary("STOR " + name, src)
            if ftp.size(name) != im["bytes"]:
                raise ValueError("Missing verified FTP upload")
            pipe.send({"kind": "image_ack", "index": im["index"]})
        pipe.send({"kind": "complete", "at_ns": time.perf_counter_ns()})


def receiver(host, settings):
    import sys
    library = Path(__file__).with_name("ftp_runtime.zip")
    if library.is_file() and str(library) not in sys.path:
        sys.path.insert(0, str(library))
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler
    from pyftpdlib.ioloop import IOLoop
    from pyftpdlib.servers import FTPServer
    from uuid import uuid4

    root = Path(settings["storage"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    auth = DummyAuthorizer()
    auth.add_user(USER, password(), str(root), perm="wl")
    pattern = re.compile(r"([\w-]+)\.([\w-]+)\.([123])\.([1-9][0-9]{0,7})\.([0-9a-f]{64})\.jpg")

    class UploadHandler(FTPHandler):
        authorizer = auth
        passive_ports = range(50000, 50010)
        proto_cmds = {k: v for k, v in FTPHandler.proto_cmds.items()
                      if k in "USER PASS TYPE PASV EPSV STOR SIZE QUIT NOOP".split()}
        verified = None
        pending = None

        def ftp_STOR(self, file, mode="w"):
            self.verified = None
            path = Path(file)
            match = pattern.fullmatch(path.name)
            if path.parent != root or not match or self._current_type != "i" or self.pending:
                self.respond("550 Invalid binary upload.")
                return
            device, cycle, index, size, sha = match.groups()
            try:
                dest = root / identifier(device) / identifier(cycle) / (index + ".jpg")
            except ValueError:
                self.respond("550 Invalid identity.")
                return
            if dest.resolve() != dest or dest.exists() or int(size) > settings["max_image_bytes"]:
                self.respond("550 Invalid destination or size.")
                return
            tmp = root / (uuid4().hex + ".part")
            self.pending = (path, dest, int(size), sha)
            if super().ftp_STOR(str(tmp)) is None:
                self.pending = None
                return
            return str(tmp)

        def on_incomplete_file_received(self, file):
            self.pending = None
            Path(file).unlink(missing_ok=True)

        def on_file_received(self, file):
            path, dest, size, sha = self.pending
            self.pending = None
            tmp = Path(file)
            try:
                if tmp.stat().st_size != size or digest(tmp.read_bytes()) != sha:
                    return
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    return
                tmp.replace(dest)
                append_json(root / "receiver.jsonl", dict(utc=utc(), protocol="ftp",
                            device_id=dest.parent.parent.name, cycle_id=dest.parent.name,
                            index=int(dest.stem), bytes=size, sha256=sha, status="stored"))
                self.verified = (path, dest)
            finally:
                tmp.unlink(missing_ok=True)

        def ftp_SIZE(self, path):
            # A 226 reply alone only indicates that the data connection closed.
            if not self.verified or self.verified[0] != Path(path):
                self.respond("550 Upload not verified.")
                return
            super().ftp_SIZE(str(self.verified[1]))

    return FTPServer((host, settings["port"]), UploadHandler, ioloop=IOLoop())
