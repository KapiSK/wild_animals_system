import ast
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from original_server.tools.sync_production_data import command, validate_target, require_stopped


class SyncTests(unittest.TestCase):
    def test_preview_allowlist_and_backup(self):
        preview = command('slab@host:/production', Path('/test'))
        self.assertIn('--dry-run', preview)
        self.assertIn('--exclude=*', preview)
        self.assertIn('--no-links', preview)
        self.assertNotIn('--delete', preview)
        self.assertNotIn('--include=/pipeline.sqlite3', preview)
        self.assertNotIn('--include=/.env', preview)
        apply = command('slab@host:/production', Path('/test'), Path('/backup'))
        self.assertNotIn('--dry-run', apply)
        self.assertIn('--backup-dir=' + str(Path('/backup')), apply)

    def test_destination_and_service_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                validate_target(root)
            target = root / 'test_web' / 'original_server'
            target.mkdir(parents=True)
            (target / 'server.py').write_text("# .disable_notifications", encoding='utf-8')
            self.assertEqual(validate_target(target), target.resolve())
            with patch('subprocess.check_output', return_value='LoadState=loaded\nActiveState=active\n'):
                with self.assertRaises(ValueError):
                    require_stopped(target)
            with patch('subprocess.check_output', return_value=(
                    'LoadState=loaded\nActiveState=inactive\nWorkingDirectory=' + str(target) + '\n')):
                require_stopped(target)

    def test_notification_guard_prevents_smtp(self):
        # Execute the real function without loading model dependencies/server startup.
        server = Path(__file__).resolve().parents[1] / 'server.py'
        tree = ast.parse(server.read_text(encoding='utf-8'))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'send_email')
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / '.disable_notifications').touch()
            smtp = Mock()
            env = {'Path': Path, 'STATE_DIR': Path(tmp), 'logger': Mock(), 'smtplib': smtp}
            exec(compile(ast.Module(body=[function], type_ignores=[]), str(server), 'exec'), env)
            self.assertFalse(env['send_email']('test', 'body'))
            smtp.SMTP.assert_not_called()


if __name__ == '__main__':
    unittest.main()
