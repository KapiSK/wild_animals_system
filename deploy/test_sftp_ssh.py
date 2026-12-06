"""Loopback-only SSH/SFTP integration, with ephemeral test keys and cloud API."""
import os
import hashlib
from pathlib import PurePosixPath
import socket
import threading
import unittest

import paramiko

from file_transfer import send_sftp
from test_sftp_pipeline import CloudFixture


class PublicKeyOnly(paramiko.ServerInterface):
    def __init__(self, client_key):
        self.client_key = client_key
    def get_allowed_auths(self, username):
        return 'publickey'
    def check_auth_publickey(self, username, key):
        if username == 'edge-upload' and key.asbytes() == self.client_key.asbytes():
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED
    def check_channel_request(self, kind, channel_id):
        return paramiko.OPEN_SUCCEEDED if kind == 'session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED


class TestInboxServer(paramiko.SFTPServerInterface):
    def __init__(self, server, *, inbox, client):
        super().__init__(server)
        self.inbox, self.client = inbox, client
    def local(self, path):
        path = PurePosixPath(path)
        if not path.is_relative_to('/transfer') or '..' in path.parts:
            raise PermissionError('Outside test inbox')
        return self.inbox.root / str(path.relative_to('/transfer'))
    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(self.local(path).stat())
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
    lstat = stat
    def open(self, path, flags, attr):
        try:
            descriptor = os.open(self.local(path), flags | getattr(os, 'O_BINARY', 0), 0o600)
            mode = 'r+b' if flags & os.O_RDWR else 'wb' if flags & os.O_WRONLY else 'rb'
            stream = os.fdopen(descriptor, mode)
            handle = paramiko.SFTPHandle(flags)
            if flags & (os.O_RDWR | os.O_WRONLY):
                handle.writefile = stream
            if not flags & os.O_WRONLY:
                handle.readfile = stream
            return handle
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
    def rename(self, oldpath, newpath):
        try:
            self.local(oldpath).rename(self.local(newpath))
            if newpath.endswith('.ready'):
                self.inbox.process(self.local(newpath), self.client)
            return paramiko.SFTP_OK
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)


class RealSshTests(CloudFixture):
    def setUp(self):
        super().setUp()
        self.inbox.scan(self.client)
        self.host_key = paramiko.RSAKey.generate(2048)
        self.client_key = paramiko.RSAKey.generate(2048)
        self.key_file = self.root / 'client-key'
        self.client_key.write_private_key_file(str(self.key_file))
        self.listener = socket.socket()
        self.listener.bind(('127.0.0.1', 0))
        self.listener.listen(1)
        self.listener.settimeout(5)
        self.port = self.listener.getsockname()[1]
        self.known_file = self.root / 'known_hosts'
        self.write_known(self.host_key)
        self.stop_event = threading.Event()
        self.transport = None
        self.server_errors = []
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.config = {'host': '127.0.0.1', 'port': self.port, 'username': 'edge-upload',
                       'key_filename': str(self.key_file), 'known_hosts': str(self.known_file),
                       'timeout': 5, 'receipt_timeout': 5}
        self.source = self.root / 'source.jpg'
        self.source.write_bytes(self.data)

    def write_known(self, key):
        self.known_file.write_text(f'[127.0.0.1]:{self.port} {key.get_name()} {key.get_base64()}\n')

    def serve(self):
        try:
            connection, _ = self.listener.accept()
            with paramiko.Transport(connection) as transport:
                self.transport = transport
                transport.add_server_key(self.host_key)
                transport.set_subsystem_handler('sftp', paramiko.SFTPServer, TestInboxServer,
                                                 inbox=self.inbox, client=self.client)
                transport.start_server(server=PublicKeyOnly(self.client_key))
                while transport.is_active() and not self.stop_event.wait(0.05):
                    pass
        except (OSError, EOFError, paramiko.SSHException) as exc:
            self.server_errors.append(exc)

    def close_server(self):
        self.stop_event.set()
        if self.transport:
            self.transport.close()
        self.listener.close()
        self.thread.join(timeout=6)

    def test_real_ssh_upload_reaches_cloud_receipt(self):
        receipt = send_sftp(self.source, self.manifest(), self.config)
        self.assertEqual(receipt['receipt_id'], 'CAM01-0001:1')
        self.assertEqual(self.store.image('CAM01-0001:1')['hash'], self.manifest()['sha256'])
        self.assertTrue(self.source.exists())

    def test_changed_host_key_is_rejected_before_upload(self):
        self.write_known(paramiko.RSAKey.generate(2048))
        with self.assertRaises(paramiko.BadHostKeyException):
            send_sftp(self.source, self.manifest(), self.config)
        self.assertIsNone(self.store.image('CAM01-0001:1'))

    def test_real_ssh_video_reaches_durable_cloud_receipt(self):
        source = self.root / 'KD1X001.mov'
        source.write_bytes(b'example MOV payload')
        receipt = send_sftp(source, {'kind': 'video', 'filename': source.name,
            'camera_id': 'KD1', 'sequence': '123', 'event_id': 'KD1_123'}, self.config)
        self.assertEqual(receipt['receipt_id'], 'video:KD1:123')
        self.assertEqual(receipt['sha256'], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(len(list((self.root / 'video_dir').rglob('*.mov'))), 1)

    def test_unknown_host_key_is_rejected_before_upload(self):
        self.known_file.write_text('')
        with self.assertRaises(paramiko.SSHException):
            send_sftp(self.source, self.manifest(), self.config)
        self.assertIsNone(self.store.image('CAM01-0001:1'))

    def test_wrong_client_key_is_rejected_before_upload(self):
        paramiko.RSAKey.generate(2048).write_private_key_file(str(self.key_file))
        # Paramiko may report the final key-format attempt as SSHException after
        # the supplied RSA key was denied; both are authentication failures.
        with self.assertRaises(paramiko.SSHException):
            send_sftp(self.source, self.manifest(), self.config)
        self.assertIsNone(self.store.image('CAM01-0001:1'))


if __name__ == '__main__':
    unittest.main()
