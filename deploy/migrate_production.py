#!/usr/bin/env python3
"""Switch an existing Linux systemd deployment to system v2.0, retaining state.

Use the migrate_production.sh entry point in each server directory. No writes
are made by the default --check. See each server's PRODUCTION_MIGRATION.md.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
import urllib.request
import urllib.parse


UNIT_ROOT = Path('/etc/systemd/system')
BACKUP_ROOT = Path('/var/backups/wild-animals-handover')
DROPIN = '90-directory-handover.conf'


def run(*args, check=True):
    return subprocess.run([str(x) for x in args], check=check, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def property_value(service, name):
    return run('systemctl', 'show', service, '--property=' + name, '--value').stdout.strip()


def service_name(value):
    if not value.endswith('.service'):
        value += '.service'
    if not re.fullmatch(r'[A-Za-z0-9_-]+\.service', value):
        raise ValueError('Use a plain system service name (no paths or templates).')
    return value


def unit_quote(value, command=False):
    value = str(value)
    if any(c in value for c in '\r\n\x00'):
        raise ValueError('Newlines/NUL are not allowed in systemd values.')
    value = value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%')
    if command:
        value = value.replace('$', '$$')
    return '"' + value + '"'


def command_line(args):
    return ' '.join(unit_quote(x, command=True) for x in args)


def path_value(path):
    value = str(path)
    if any(c in value for c in '\r\n\x00\\') or value != value.strip():
        raise ValueError('Unsupported characters in directory path.')
    # WorkingDirectory is one path, not an ExecStart argument list.
    return value.replace('%', '%%')


def validate_paths(new, old, venv):
    for path in (new, old, venv):
        path_value(path)
    if ':' in str(new.parents[1]):
        raise ValueError('Checkout path must not contain a colon (PYTHONPATH separator).')


def override_text(new, old, venv, role, port, inbox=False, inbox_cwd=None):
    repo = new.parents[1]
    python = venv / 'bin/python'
    if inbox:
        command = [python, repo / 'transfer_receiver.py', '--transport', 'sftp',
                   '--role', role, '--env-file', old / '.env.transfer']
    elif role == 'edge':
        command = [python, '-m', 'uvicorn', 'main:app', '--app-dir', new,
                   '--host', '0.0.0.0', '--port', str(port)]
    else:
        command = [python, new / 'server.py']
    return ('# Managed by deploy/migrate_production.py\n[Service]\n'
            f'WorkingDirectory={path_value(inbox_cwd if inbox else old)}\n'
            f'Environment={unit_quote("WILD_ANIMAL_STATE_DIR=" + str(old))}\n'
            f'Environment={unit_quote("PYTHONPATH=" + str(new) + ":" + str(new.parent) + ":" + str(repo))}\n'
            f'Environment={unit_quote("PATH=" + str(venv / "bin") + ":/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")}\n'
            'ExecStart=\n'
            f'ExecStart={command_line(command)}\n')


def inspect_service(name):
    if property_value(name, 'LoadState') != 'loaded':
        raise ValueError(f'Existing service is not loaded: {name}')
    if property_value(name, 'Type') not in ('simple', 'exec'):
        raise ValueError(f'Only simple/exec services are supported: {name}')
    if property_value(name, 'DynamicUser') == 'yes' or property_value(name, 'RootDirectory'):
        raise ValueError(f'DynamicUser/chroot requires a deployment-specific migration: {name}')
    if property_value(name, 'EnvironmentFiles'):
        raise ValueError(f'{name} uses EnvironmentFile. Review those overrides separately; '
                         'this script supports the existing setup scripts that load app .env directly.')
    if property_value(name, 'UnsetEnvironment'):
        raise ValueError(f'{name} uses UnsetEnvironment; review it before a deployment-specific migration.')
    cwd = property_value(name, 'WorkingDirectory')
    if not cwd.startswith('/') or not Path(cwd).is_dir():
        raise ValueError(f'Existing WorkingDirectory must exist: {name}')
    state = property_value(name, 'ActiveState')
    if state not in ('active', 'inactive', 'failed'):
        raise ValueError(f'Service is transitioning; retry later: {name} ({state})')
    command = property_value(name, 'ExecStart')
    match = re.search(r'path=(.*?) ; argv\[\]=', command)
    if not match or not os.access(match.group(1), os.X_OK):
        raise ValueError(f'Original ExecStart executable is missing; rollback would be impossible: {name}')
    return {'name': name, 'user': property_value(name, 'User') or 'root',
            'cwd': cwd, 'active': state == 'active',
            'enabled': property_value(name, 'UnitFileState')}


def inspect(args):
    new = args.new_dir.resolve()
    old = (args.old_dir or new.parents[1] / new.name).resolve()
    venv = (args.venv or new / 'venv-handover').absolute()
    entry = 'main.py' if args.role == 'edge' else 'server.py'
    if old == new:
        raise ValueError('--old-dir must be the separate, existing production directory.')
    if args.role == 'cloud' and not (new / 'video_receipts.py').is_file():
        raise ValueError('Required cloud video_receipts.py is missing.')
    for path in (new / entry, new / 'requirements.txt', old / entry, old / '.env',
                 new.parents[1] / 'pipeline_common.py', new.parents[1] / 'node_health.py', new.parents[1] / 'transfer_receiver.py',
                 new.parents[1] / 'transfer_protocol.py', new.parents[1] / 'file_transfer.py'):
        if not path.is_file():
            raise ValueError(f'Required file missing: {path}. Preserve the old deployment before updating Git.')
    validate_paths(new, old, venv)
    main = inspect_service(args.service)
    if Path(main['cwd']).resolve() != old:
        raise ValueError('--old-dir must match the existing main service WorkingDirectory.')
    services = [main]
    # FTP is intentionally outside this SFTP deployment.
    unsupported = ['wild-animal-edge-ftp.service'] if args.role == 'edge' else []
    for name in unsupported:
        if property_value(name, 'LoadState') == 'loaded':
            raise ValueError(f'{name}: this checkout does not implement that transport/role. '
                             'Migrate its implementation separately before switching production.')
    if property_value(args.sftp_service, 'LoadState') == 'loaded':
        if args.sftp_service == args.service:
            raise ValueError('Main and SFTP services must be different.')
        if not (old / '.env.transfer').is_file():
            raise ValueError('Existing SFTP service requires old-dir/.env.transfer.')
        services.append(inspect_service(args.sftp_service))
    for index, service in enumerate(services):
        target = UNIT_ROOT / (service['name'] + '.d') / DROPIN
        if target.exists() or target.is_symlink() or target.parent.is_symlink():
            raise ValueError(f'Handover override already exists or directory is a symlink: {target}. '
                             'Use its recorded rollback first; do not overwrite it.')
        service['override'] = str(target)
        service['text'] = override_text(new, old, venv, args.role, args.port,
                                        inbox=index > 0, inbox_cwd=Path(service['cwd']))
    print(f'Role: {args.role}\nCode: {new}\nState (retained): {old}\nNew venv: {venv}')
    for service in services:
        print(f"Service: {service['name']} user={service['user']} active={service['active']} enabled={service['enabled']}")
        print(service['text'])
    print('Review custom ExecStart arguments, EnvironmentFile overrides, timers, cron, proxy and backup paths.')
    print('No data/DB/model files will be moved. Old deployment and shared repository modules must be backed up separately.')
    return new, old, venv, services


def as_user(user, *args):
    return run('runuser', '-u', user, '--', *args)


def prepare(args, new, venv, services):
    user = services[0]['user']
    marker = venv / '.handover-ready'
    if venv.exists():
        if not marker.is_file() or marker.read_text() != str(venv):
            raise ValueError(f'Refusing to reuse a moved, incomplete or unmarked venv: {venv}. '
                             'Choose a fresh --venv path.')
        print('Prepared venv already exists; use a fresh --venv path to rebuild dependencies.')
        return
    print('Building a separate venv. Production services keep running.', flush=True)
    options = ['--system-site-packages'] if args.role == 'edge' else []
    as_user(user, 'python3', '-m', 'venv', *options, venv)
    # Use Python -m pip: activation scripts/shebangs in an old moved venv are unsafe.
    pip = [venv / 'bin/python', '-m', 'pip', 'install', '--no-cache-dir']
    # Tempfiles stay on the checkout filesystem rather than Pi /tmp (often tmpfs).
    temp = venv / 'tmp'
    as_user(user, 'mkdir', '-p', temp)
    def install(*packages):
        subprocess.run(['runuser', '-u', user, '--', 'env', f'TMPDIR={temp}',
                        *map(str, pip), *map(str, packages)], check=True)
    install('--upgrade', 'pip')
    constraints = []
    if args.role == 'edge':
        constraints = ['-c', new / 'constraints-pi-cpu.txt']
        install('--index-url', 'https://download.pytorch.org/whl/cpu',
                '--only-binary=:all:', *constraints, 'torch', 'torchvision')
    if args.constraints:
        constraints += ['-c', args.constraints.resolve()]
    install(*constraints, '-r', new / 'requirements.txt')
    as_user(user, venv / 'bin/python', '-m', 'pip', 'check')
    marker.write_text(str(venv))
    print('Venv prepared. Run --apply during the maintenance window.')


def validate_runtime(args, old, venv, services):
    marker = venv / '.handover-ready'
    if not marker.is_file() or marker.read_text() != str(venv):
        raise ValueError('Run --prepare first, using the same --venv path if specified.')
    # No app import: importing server.py can load/download models or create DBs.
    script = '''
import os, sys
import json
from pathlib import Path
from dotenv import dotenv_values
state, role = Path(sys.argv[1]), sys.argv[2]
sys.path.insert(0, sys.argv[4])
os.chdir(state)
assert os.access(state, os.R_OK | os.W_OK | os.X_OK), 'State directory access denied'
values = dotenv_values(state / '.env')
values.update(json.loads(sys.argv[3]))
import fastapi, uvicorn, httpx, multipart
if role == 'edge':
    import ultralytics, torch, torchvision
    assert torch.version.cuda is None, 'Expected CPU PyTorch on edge'
    if values.get('CLOUD_TRANSFER_MODE', 'http').lower() == 'sftp':
        import paramiko
        from file_transfer import config_from_env, validate_config
        os.environ.update({k: v for k, v in values.items() if v is not None})
        validate_config(config_from_env())
    model = Path(values.get('EDGE_MODEL_PATH') or 'best.onnx')
else:
    import yolov5, cv2, speciesnet
    model = Path('md_v5a.0.0.pt')
if not model.is_absolute():
    model = state / model
assert model.is_file() and os.access(model, os.R_OK), 'Existing model missing or unreadable'
'''
    # Only non-secret runtime settings go on the subprocess command line.
    environment = dict(item.split('=', 1) for item in shlex.split(
        property_value(services[0]['name'], 'Environment')) if '=' in item)
    checked = {key: value for key, value in environment.items()
               if key in ('EDGE_MODEL_PATH', 'CLOUD_TRANSFER_MODE', 'SFTP_HOST', 'SFTP_PORT',
                          'SFTP_USER', 'SFTP_KEY_FILE', 'SFTP_KNOWN_HOSTS', 'SFTP_REMOTE_ROOT',
                          'SFTP_TIMEOUT', 'SFTP_RECEIPT_TIMEOUT')}
    try:
        as_user(services[0]['user'], venv / 'bin/python', '-c', script, old, args.role,
                json.dumps(checked), args.new_dir.resolve().parents[1])
    except subprocess.CalledProcessError as exc:
        last = (exc.stderr or '').strip().splitlines()
        if last and last[-1].startswith(('AssertionError:', 'ModuleNotFoundError:')):
            raise ValueError('Runtime preflight: ' + last[-1]) from exc
        raise
    for service in services[1:]:
        as_user(service['user'], venv / 'bin/python', '-c',
                'import sys, httpx, dotenv; open(sys.argv[1]).close()', old / '.env.transfer')


def write_manifest(backup, manifest):
    temporary = backup / 'manifest.tmp'
    temporary.write_text(json.dumps(manifest, indent=2) + '\n')
    temporary.replace(backup / 'manifest.json')


def restore(manifest):
    # Validate every target before stopping anything. Never remove operator edits.
    for service in manifest['services']:
        target = UNIT_ROOT / (service_name(service['name']) + '.d') / DROPIN
        if target.is_symlink() or target.parent.is_symlink():
            raise ValueError(f'Refusing symlink override: {target}')
        if target.exists() and target.read_text() != service['text']:
            raise ValueError(f'Override changed since handover; review manually: {target}')
    names = [s['name'] for s in manifest['services']]
    run('systemctl', 'stop', *reversed(names))
    for service in manifest['services']:
        target = UNIT_ROOT / (service['name'] + '.d') / DROPIN
        target.unlink(missing_ok=True)
    run('systemctl', 'daemon-reload')
    for service in manifest['services']:
        if service['active']:
            run('systemctl', 'start', service['name'])
    # Enable/disable state was never changed. Data and live .env are not restored.


def owns_listener(pid, port):
    """Do not accept a response from an unrelated API on the requested port."""
    sockets = set()
    for fd in Path('/proc', pid, 'fd').iterdir():
        try:
            link = os.readlink(fd)
        except FileNotFoundError:
            continue
        if link.startswith('socket:['):
            sockets.add(link[8:-1])
    for protocol in ('tcp', 'tcp6'):
        for row in Path('/proc', pid, 'net', protocol).read_text().splitlines()[1:]:
            fields = row.split()
            if (fields[3] == '0A' and int(fields[1].split(':')[1], 16) == port
                    and fields[9] in sockets):
                return True
    return False


def wait_ready(service, url, role, timeout):
    deadline = time.monotonic() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    previous_pid = None
    successes = 0
    while time.monotonic() < deadline:
        try:
            if property_value(service, 'ActiveState') != 'active':
                raise ValueError('Service not active')
            pid = property_value(service, 'MainPID')
            if not pid or pid == '0':
                raise ValueError('Service has no MainPID')
            if not owns_listener(pid, urllib.parse.urlsplit(url).port or 80):
                raise ValueError('MainPID is not listening on the health-check port')
            with opener.open(url, timeout=5) as response:
                payload = json.load(response)
            valid = (payload.get('status') == 'ok' if role == 'edge'
                     else '/upload' in payload.get('paths', {}))
            if not valid:
                raise ValueError('Unexpected health response')
            successes = successes + 1 if previous_pid == pid else 1
            previous_pid = pid
            if successes >= 3:
                return
        except (OSError, ValueError):
            successes = 0
        time.sleep(2)
    raise RuntimeError('API readiness timed out; inspect journalctl. Inference/transfer needs a separate field test.')


def apply(args, new, old, venv, services):
    validate_runtime(args, old, venv, services)
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = BACKUP_ROOT / (args.role + '-' + time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + f'-{os.getpid()}')
    backup.mkdir(mode=0o700)
    manifest = {'role': args.role, 'new': str(new), 'old': str(old),
                'services': services, 'status': 'prepared'}
    for service in services:
        (backup / (service['name'] + '.txt')).write_text(run('systemctl', 'cat', service['name']).stdout)
    for name in ('.env', '.env.transfer'):
        if (old / name).exists():
            shutil.copyfile(old / name, backup / name)
            (backup / name).chmod(0o600)
    (backup / 'new-packages.txt').write_text(as_user(services[0]['user'], venv / 'bin/python', '-m', 'pip', 'freeze').stdout)
    write_manifest(backup, manifest)
    print(f'Rollback record: {backup}', flush=True)
    # Backups exist before the first service mutation. Stop importers before API.
    try:
        run('systemctl', 'stop', *reversed([s['name'] for s in services]))
        for service in services:
            target = Path(service['override'])
            target.parent.mkdir(exist_ok=True)
            with target.open('x') as stream:
                stream.write(service['text'])
        run('systemctl', 'daemon-reload')
        run('systemd-analyze', 'verify', *[s['name'] for s in services])
        # Ensure later drop-ins did not silently override the migration settings.
        for index, service in enumerate(services):
            expected_cwd = service['cwd'] if index else str(old)
            if property_value(service['name'], 'WorkingDirectory') != expected_cwd:
                raise ValueError('A later override changes WorkingDirectory.')
            actual = property_value(service['name'], 'ExecStart')
            if str(venv / 'bin/python') not in actual:
                raise ValueError('A later override changes ExecStart.')
        run('systemctl', 'start', services[0]['name'])
        url = args.health_url or f'http://127.0.0.1:{args.port}/' + ('healthz' if args.role == 'edge' else 'openapi.json')
        wait_ready(services[0]['name'], url, args.role, args.timeout)
        for service in services[1:]:
            if service['active']:
                run('systemctl', 'start', service['name'])
                time.sleep(3)
                if property_value(service['name'], 'ActiveState') != 'active':
                    raise RuntimeError('SFTP importer failed to start.')
        manifest['status'] = 'applied'
        write_manifest(backup, manifest)
    except BaseException:
        print('Switch failed; restoring previous service configuration.', file=sys.stderr, flush=True)
        try:
            restore(manifest)
        except BaseException as recovery_error:
            manifest['status'] = 'rollback-failed'
            write_manifest(backup, manifest)
            raise RuntimeError(f'Automatic rollback failed. Keep senders paused, inspect systemctl/journalctl '
                               f'and recover using the record at {backup}.') from recovery_error
        manifest['status'] = 'rolled-back-after-failure'
        write_manifest(backup, manifest)
        raise
    print('Code switch and API check succeeded. Verify inference, queued transfers and notifications before ending maintenance.')
    print(f'Rollback: sudo bash "{new / "migrate_production.sh"}" --rollback "{backup}"')


def rollback(args):
    backup = args.rollback.resolve()
    if BACKUP_ROOT.resolve() not in backup.parents:
        raise ValueError('Rollback record must be under /var/backups/wild-animals-handover.')
    for path in (backup, backup / 'manifest.json'):
        info = path.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError('Rollback records must be root-owned and not writable by group/others.')
    manifest = json.loads((backup / 'manifest.json').read_text())
    if manifest['role'] != args.role or Path(manifest['new']) != args.new_dir.resolve():
        raise ValueError('Rollback record belongs to a different deployment.')
    if manifest['status'].startswith('rolled-back'):
        print('This record has already been rolled back; no changes made.')
        return
    restore(manifest)
    manifest['status'] = 'rolled-back'
    write_manifest(backup, manifest)
    print('Previous service configuration restored. Check the old API and journal; current data/.env were retained.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--role', required=True, choices=['edge', 'cloud'])
    parser.add_argument('--new-dir', required=True, type=Path)
    parser.add_argument('--old-dir', type=Path)
    parser.add_argument('--service', type=service_name)
    parser.add_argument('--sftp-service', type=service_name)
    parser.add_argument('--venv', type=Path, help='Fresh venv path; use the same path for prepare/apply')
    parser.add_argument('--constraints', type=Path, help='Optional pip constraints, e.g. reviewed production versions')
    parser.add_argument('--port', type=int, default=8000, help='Edge listen port / cloud readiness port (cloud PORT stays in .env)')
    parser.add_argument('--health-url', help='Local edge /healthz or cloud /openapi.json URL')
    parser.add_argument('--timeout', type=int, default=180)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true', help='Read-only plan (default)')
    modes.add_argument('--prepare', action='store_true', help='Install separate venv without stopping services')
    modes.add_argument('--apply', action='store_true', help='Switch services during maintenance')
    modes.add_argument('--rollback', type=Path, metavar='BACKUP_DIR')
    args = parser.parse_args()
    args.service = args.service or ('wild-animal-edge-main.service' if args.role == 'edge' else 'wild-animal-server-main.service')
    args.sftp_service = args.sftp_service or f'wild-animal-{args.role}-sftp-inbox.service'
    if not 1 <= args.port <= 65535 or args.timeout < 1:
        parser.error('Invalid port or timeout')
    if args.health_url:
        parsed = urllib.parse.urlsplit(args.health_url)
        if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
            parser.error('--health-url must be a local HTTP URL served directly by this service')
    if sys.platform != 'linux':
        parser.error('Run this on the target Linux server with systemd; Windows is not supported.')
    if args.prepare or args.apply or args.rollback:
        if os.geteuid() != 0:
            parser.error('Use sudo for --prepare, --apply and --rollback.')
        os.umask(0o077)
    try:
        if args.rollback:
            rollback(args)
            return
        new, old, venv, services = inspect(args)
        if args.prepare:
            prepare(args, new, venv, services)
        elif args.apply:
            apply(args, new, old, venv, services)
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        # Tool stderr can contain credentials from package URLs or .env exceptions.
        # Do not dump it automatically to the operator's terminal/log collector.
        if isinstance(exc, subprocess.CalledProcessError):
            print(f'ERROR: {exc.cmd[0]} failed (exit {exc.returncode}); inspect local service/package logs.', file=sys.stderr)
        else:
            print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
