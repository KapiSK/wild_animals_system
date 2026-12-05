"""Pull standard-layout production data on the Linux test host; preview by default."""
import argparse
from datetime import datetime
from pathlib import Path
import re
import shlex
import subprocess


DIRECTORIES = (
    'received_images', 'processed_images', 'received_videos', 'event_metadata',
    'speciesnet_results', 'observation_annotations', 'camera_locations',
)
FILES = ('mac_mapping.json',)
SERVICE = 'wild-animal-server-local'
MARKER = '.disable_notifications'


def command(source, target, backup=None):
    args = ['rsync', '-rt', '--checksum', '--itemize-changes', '--stats',
            '--no-links', '--exclude=.*', '-e', 'ssh -o BatchMode=yes']
    for name in DIRECTORIES:
        args += ['--include=/' + name + '/***']
    for name in FILES:
        args += ['--include=/' + name]
    args += ['--exclude=*']
    if backup is None:
        args += ['--dry-run']
    else:
        args += ['--backup', '--backup-dir=' + str(backup)]
    return args + [source.rstrip('/') + '/', str(target) + '/']


def validate_target(target):
    target = target.resolve(strict=True)
    if 'test_web' not in target.parts or target.name != 'original_server':
        raise ValueError('Destination must be test_web/.../original_server (never production).')
    if not (target / 'server.py').is_file():
        raise ValueError('Destination server.py was not found.')
    if MARKER not in (target / 'server.py').read_text(encoding='utf-8'):
        raise ValueError('Update the test server code first: notification guard is missing.')
    for name in (*DIRECTORIES, *FILES, MARKER):
        path = target / name
        if path.is_symlink() or (path.is_dir() and any(p.is_symlink() for p in path.rglob('*'))):
            raise ValueError('Symlinks are not supported in destination data: ' + name)
    return target


def require_stopped(target):
    info = subprocess.check_output(
        ['systemctl', 'show', SERVICE, '--property=WorkingDirectory',
         '--property=ActiveState', '--property=LoadState'], text=True)
    values = dict(line.split('=', 1) for line in info.splitlines() if '=' in line)
    if values.get('LoadState') != 'loaded' or values.get('ActiveState') not in ('inactive', 'failed'):
        raise ValueError('Stop wild-animal-server-local before applying the sync.')
    if Path(values.get('WorkingDirectory', '/')).resolve() != target:
        raise ValueError('Service WorkingDirectory does not match the destination.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='slab@163.44.111.69')
    parser.add_argument('--source', default='/home/slab/prod_env/wild_animals_system/original_server')
    parser.add_argument('--target', type=Path,
                        default=Path.home() / 'test_web/wild_animals_system/original_server')
    parser.add_argument('--apply', action='store_true', help='Write data; default is dry-run')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.@-]*', args.host):
        parser.error('Invalid SSH host.')
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', args.source):
        parser.error('Source must be an absolute path without spaces or shell characters.')
    try:
        target = validate_target(args.target)
        backup = None
        if args.apply:
            require_stopped(target)
            backup = target.parent / 'sync_backups' / datetime.now().strftime('%Y%m%dT%H%M%S%f')
            backup.mkdir(parents=True, mode=0o700)
            (target / MARKER).write_text('Production data copy: test email disabled.\n', encoding='utf-8')
        args_list = command(args.host + ':' + args.source, target, backup)
        print(shlex.join(args_list), flush=True)
        subprocess.run(args_list, check=True)
        if backup:
            print('Updated. Overwritten files backed up at:', backup)
            print('Service remains stopped. Inspect data, then start it manually. Email is disabled.')
        else:
            print('Preview only. No files changed. Stop the test service, then use --apply.')
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, str(exc) + '\nSync did not complete; do not restart until checked.\n')


if __name__ == '__main__':
    main()
