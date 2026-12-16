"""Offline tests; never call real systemctl, pip, or mutate production files."""
import argparse
import ast
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('migration', Path(__file__).with_name('migrate_production.py'))
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


class UnitGenerationTests(unittest.TestCase):
    def setUp(self):
        self.new = PurePosixPath('/srv/test2/system v2.0/original_server')
        self.old = PurePosixPath('/srv/test2/original_server')
        self.venv = self.new / 'venv-handover'

    def test_cloud_uses_new_code_but_retains_state(self):
        text = migration.override_text(self.new, self.old, self.venv, 'cloud', 8000)
        self.assertIn(f'WorkingDirectory={self.old}\n', text)
        self.assertIn(f'"WILD_ANIMAL_STATE_DIR={self.old}"', text)
        self.assertIn(f'"{self.venv}/bin/python" "{self.new}/server.py"', text)
        self.assertIn('ExecStart=\nExecStart=', text)
        self.assertNotIn('User=', text)
        self.assertNotIn('API_TOKEN=', text)

    def test_edge_selects_new_module_and_preserves_custom_port(self):
        text = migration.override_text(self.new, self.old, self.venv, 'edge', 8012)
        self.assertIn(f'"--app-dir" "{self.new}"', text)
        self.assertIn('"--port" "8012"', text)

    def test_sftp_keeps_previous_working_directory_and_configuration(self):
        text = migration.override_text(self.new, self.old, self.venv, 'edge', 8000,
                                       inbox=True, inbox_cwd=PurePosixPath('/srv/old checkout'))
        self.assertIn('WorkingDirectory=/srv/old checkout\n', text)
        self.assertIn(f'"{self.old}/.env.transfer"', text)
        self.assertIn('"/srv/test2/transfer_receiver.py"', text)

    def test_cloud_importer_uses_cloud_role(self):
        text = migration.override_text(self.new, self.old, self.venv, 'cloud', 8000,
                                       inbox=True, inbox_cwd=PurePosixPath('/srv/test2'))
        self.assertIn('"--role" "cloud"', text)

    def test_systemd_specifier_and_variable_escaping(self):
        self.assertEqual(migration.unit_quote('a% b$HOME', command=True), '"a%% b$$HOME"')
        self.assertEqual(migration.unit_quote('ENV=$HOME'), '"ENV=$HOME"')
        with self.assertRaises(ValueError):
            migration.unit_quote('path\nExecStart=bad')
        with self.assertRaises(ValueError):
            migration.service_name('../../other')


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.units = self.root / 'systemd'
        self.units.mkdir()
        self.backups = self.root / 'backups'
        self.old = self.root / 'old'
        self.old.mkdir()
        (self.old / '.env').write_text('API_TOKEN=do-not-print\n')
        (self.old / 'pipeline.sqlite3').write_bytes(b'unchanged-state')
        self.new = self.root / 'system v2.0' / 'app'
        self.new.mkdir(parents=True)
        self.venv = self.new / 'venv-handover'
        self.services = []
        for name, active in [('main.service', True), ('inbox.service', False)]:
            self.services.append({'name': name, 'user': 'operator', 'cwd': str(self.old),
                                  'active': active, 'enabled': 'enabled',
                                  'override': str(self.units / (name + '.d') / migration.DROPIN),
                                  'text': '[Service]\nExecStart=\nExecStart=/new/python\n'})
        self.args = argparse.Namespace(role='edge', port=8000, health_url=None, timeout=5)
        self.addCleanup(patch.stopall)
        patch.object(migration, 'UNIT_ROOT', self.units).start()
        patch.object(migration, 'BACKUP_ROOT', self.backups).start()
        patch.object(migration, 'validate_runtime').start()
        patch.object(migration, 'as_user', return_value=subprocess.CompletedProcess([], 0, 'packages', '')).start()
        self.output = io.StringIO()
        redirect = contextlib.redirect_stdout(self.output)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def test_verify_failure_restores_only_originally_running_services(self):
        calls = []
        def runner(*args, **kwargs):
            calls.append(args)
            if args[0] == 'systemd-analyze':
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0, 'original unit', '')
        with patch.object(migration, 'run', side_effect=runner):
            with self.assertRaises(subprocess.CalledProcessError):
                migration.apply(self.args, self.new, self.old, self.venv, self.services)
        self.assertIn(('systemctl', 'stop', 'inbox.service', 'main.service'), calls)
        self.assertIn(('systemctl', 'start', 'main.service'), calls)
        self.assertNotIn(('systemctl', 'start', 'inbox.service'), calls)
        self.assertFalse(any(Path(s['override']).exists() for s in self.services))
        self.assertEqual((self.old / 'pipeline.sqlite3').read_bytes(), b'unchanged-state')
        self.assertNotIn('do-not-print', self.output.getvalue())
        manifest = json.loads(next(self.backups.glob('*/manifest.json')).read_text())
        self.assertEqual(manifest['status'], 'rolled-back-after-failure')

    def test_health_failure_also_rolls_back(self):
        def property_value(name, key):
            if key == 'WorkingDirectory':
                return str(self.old)
            return str(self.venv / 'bin/python')
        with patch.object(migration, 'run', return_value=subprocess.CompletedProcess([], 0, 'unit', '')), \
                patch.object(migration, 'property_value', side_effect=property_value), \
                patch.object(migration, 'wait_ready', side_effect=RuntimeError('not ready')):
            with self.assertRaisesRegex(RuntimeError, 'not ready'):
                migration.apply(self.args, self.new, self.old, self.venv, self.services)
        self.assertFalse(any(Path(s['override']).exists() for s in self.services))

    def test_success_retains_dropin_and_does_not_enable_inactive_importer(self):
        def property_value(name, key):
            return str(self.old) if key == 'WorkingDirectory' else str(self.venv / 'bin/python')
        with patch.object(migration, 'run', return_value=subprocess.CompletedProcess([], 0, 'unit', '')) as run, \
                patch.object(migration, 'property_value', side_effect=property_value), \
                patch.object(migration, 'wait_ready'):
            migration.apply(self.args, self.new, self.old, self.venv, self.services)
        self.assertTrue(all(Path(s['override']).exists() for s in self.services))
        self.assertFalse(any('enable' in call.args for call in run.call_args_list))
        self.assertFalse(any(call.args == ('systemctl', 'start', 'inbox.service') for call in run.call_args_list))
        manifest = json.loads(next(self.backups.glob('*/manifest.json')).read_text())
        self.assertEqual(manifest['status'], 'applied')

    def test_operator_edit_is_rejected_before_stopping_anything(self):
        target = Path(self.services[0]['override'])
        target.parent.mkdir()
        target.write_text('operator edited this')
        with patch.object(migration, 'run') as run:
            with self.assertRaisesRegex(ValueError, 'changed since handover'):
                migration.restore({'services': self.services})
            run.assert_not_called()
        self.assertEqual(target.read_text(), 'operator edited this')

    def test_unmarked_moved_venv_is_never_reused(self):
        self.venv.mkdir()
        with patch.object(migration, 'as_user') as run:
            with self.assertRaisesRegex(ValueError, 'Refusing to reuse'):
                migration.prepare(self.args, self.new, self.venv, self.services)
            run.assert_not_called()

    def test_check_is_read_only_and_repeat_apply_is_rejected(self):
        for path in (self.new / 'main.py', self.new / 'requirements.txt', self.old / 'main.py',
                     self.root / 'pipeline_common.py', self.root / 'transfer_receiver.py',
                     self.root / 'transfer_protocol.py', self.root / 'file_transfer.py', self.root / 'node_health.py'):
            path.touch()
        args = argparse.Namespace(new_dir=self.new, old_dir=self.old, venv=None,
                                  role='edge', service='main.service', port=8000,
                                  sftp_service='inbox.service')
        before = sorted(str(p) for p in self.root.rglob('*'))
        with patch.object(migration, 'inspect_service', return_value=self.services[0].copy()), \
                patch.object(migration, 'property_value', return_value='not-found'), \
                patch.object(migration, 'validate_paths'), \
                patch.object(migration, 'path_value', side_effect=str), \
                patch.object(migration, 'run') as run:
            migration.inspect(args)
            run.assert_not_called()
            self.assertEqual(before, sorted(str(p) for p in self.root.rglob('*')))
            target = Path(self.services[0]['override'])
            target.parent.mkdir()
            target.write_text(self.services[0]['text'])
            with self.assertRaisesRegex(ValueError, 'already exists'):
                migration.inspect(args)

    def test_cloud_sftp_is_included_in_migration(self):
        for path in (self.new / 'server.py', self.new / 'video_receipts.py', self.new / 'requirements.txt', self.old / 'server.py',
                     self.root / 'pipeline_common.py', self.root / 'transfer_receiver.py',
                     self.root / 'transfer_protocol.py', self.root / 'file_transfer.py', self.root / 'node_health.py', self.old / '.env.transfer'):
            path.touch()
        args = argparse.Namespace(new_dir=self.new, old_dir=self.old, venv=None,
                                  role='cloud', service='main.service', port=8000, sftp_service='inbox.service')
        with patch.object(migration, 'inspect_service', side_effect=[s.copy() for s in self.services]), \
                patch.object(migration, 'validate_paths'), \
                patch.object(migration, 'path_value', side_effect=str), \
                patch.object(migration, 'property_value', return_value='loaded'):
            _, _, _, services = migration.inspect(args)
            self.assertEqual(len(services), 2)
            self.assertIn('"--role" "cloud"', services[1]['text'])
        self.assertFalse(self.backups.exists())

    def test_snapshot_failure_does_not_stop_services(self):
        with patch.object(migration, 'run', side_effect=subprocess.CalledProcessError(1, ['systemctl'])), \
                patch.object(migration, 'restore', side_effect=RuntimeError('cannot recover')):
            # Initial unit snapshot failure occurs before any stop/mutation.
            with self.assertRaises(subprocess.CalledProcessError):
                migration.apply(self.args, self.new, self.old, self.venv, self.services)
        self.assertFalse(any(Path(s['override']).exists() for s in self.services))

    def test_failed_automatic_recovery_reports_record_and_stays_retryable(self):
        def runner(*args, **kwargs):
            if args[:2] == ('systemctl', 'stop'):
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0, 'unit', '')
        with patch.object(migration, 'run', side_effect=runner), \
                patch.object(migration, 'restore', side_effect=RuntimeError('cannot recover')):
            with self.assertRaisesRegex(RuntimeError, 'Automatic rollback failed'):
                migration.apply(self.args, self.new, self.old, self.venv, self.services)
        manifest = json.loads(next(self.backups.glob('*/manifest.json')).read_text())
        self.assertEqual(manifest['status'], 'rollback-failed')

    def test_already_rolled_back_record_is_a_noop(self):
        self.backups.mkdir()
        record = self.backups / 'record'
        record.mkdir()
        (record / 'manifest.json').write_text(json.dumps({'role': 'edge', 'new': str(self.new.resolve()),
                                                        'status': 'rolled-back', 'services': self.services}))
        self.args.rollback = record
        self.args.new_dir = self.new
        # Windows has no root uid/Unix mode; only mock the permission inspection.
        original_stat = Path.stat
        def stat(path, **kwargs):
            result = original_stat(path, **kwargs)
            class Info:
                st_uid = 0
                st_mode = result.st_mode & ~0o022
            return Info() if path in (record, record / 'manifest.json') else result
        with patch.object(Path, 'stat', stat), patch.object(migration, 'restore') as restore:
            migration.rollback(self.args)
            restore.assert_not_called()


class RuntimePathTests(unittest.TestCase):
    def namespace(self, state):
        source = REPO / 'system v2.0/original_server/server.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        nodes = [node for node in tree.body if
                 isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'STATE_DIR' for t in node.targets)
                 or isinstance(node, ast.FunctionDef) and node.name == 'resolve_config_path']
        namespace = {'os': os, 'Path': Path, '__file__': str(source)}
        with patch.dict(os.environ, {'WILD_ANIMAL_STATE_DIR': str(state)}):
            exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), 'exec'), namespace)
        return namespace

    def test_cloud_relative_storage_stays_under_old_state_not_new_code(self):
        state = REPO / 'original_server'
        namespace = self.namespace(state)
        for name in ('received_images', 'event_metadata', 'pipeline.sqlite3', 'user_access_config.json'):
            self.assertEqual(namespace['resolve_config_path'](name), str(state / name))

    def test_external_absolute_storage_is_preserved(self):
        namespace = self.namespace(REPO / 'original_server')
        external = str(REPO / 'external' / 'images')
        self.assertEqual(namespace['resolve_config_path'](external), external)

    def test_cloud_env_ui_and_notification_flag_share_state_directory(self):
        source = (REPO / 'system v2.0/original_server/server.py').read_text(encoding='utf-8')
        self.assertIn("load_dotenv(STATE_DIR / '.env')", source)
        self.assertIn("install_settings_routes(app, STATE_DIR / '.env'", source)
        self.assertIn("(STATE_DIR / '.disable_notifications').exists()", source)


if __name__ == '__main__':
    unittest.main()
