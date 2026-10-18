#!/usr/bin/env python3
"""Private configuration capture, consistent backups, and explicit config apply.

Does not read or copy credential/session files. Never prints private settings.
Apply only while the gateway is stopped. It does not overwrite scheduler state.
"""
from __future__ import annotations
import argparse
from contextlib import closing
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3
import subprocess

REPO = Path(__file__).resolve().parent
FILES = {
    'gateway.yaml': 'config.yaml',
    'profile.yaml': 'profiles/lifeos/config.yaml',
    'SOUL.md': 'profiles/lifeos/SOUL.md',
    'lifeos.yaml': 'profiles/lifeos/lifeos/config/lifeos.yaml',
}


def capture(home: Path) -> None:
    local = REPO / 'local'
    local.mkdir(exist_ok=True)
    for name, rel in FILES.items():
        dest = local / name
        if dest.exists():
            raise FileExistsError(f'Private override already exists: local/{name}')
    for name, rel in FILES.items():
        shutil.copy2(home / rel, local / name)
    for name, rel in [('profile-jobs.snapshot.json', 'profiles/lifeos/cron/jobs.json'),
                      ('global-jobs.snapshot.json', 'cron/jobs.json')]:
        if (home / rel).exists():
            shutil.copy2(home / rel, local / name)
    print('Captured configuration and scheduler snapshots into ignored local/. Credentials remain in Hermes home.')


def backup(home: Path) -> Path:
    dest = home / 'backups' / ('lifeos-migration-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    dest.mkdir(parents=True)
    for rel in ['config.yaml', 'SOUL.md', 'cron/jobs.json']:
        if (home / rel).is_file():
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(home / rel, target)
    profile = home / 'profiles/lifeos'
    # Do not copy live SQLite files as ordinary files. Back them up below.
    shutil.copytree(profile, dest / 'profiles/lifeos', ignore=shutil.ignore_patterns(
        '*.db', '*.db-wal', '*.db-shm', '*.sqlite', '*.sqlite3', '*.lock',
        '.env', 'auth.json', '*token*', '__pycache__'))
    databases = [home / 'state.db'] + list(profile.rglob('*.db')) + list(profile.rglob('*.sqlite')) + list(profile.rglob('*.sqlite3'))
    for source in databases:
        if source.is_file():
            target = dest / source.relative_to(home)
            target.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
                with closing(sqlite3.connect(target)) as dst:
                    src.backup(dst)
    shutil.copytree(REPO / 'local', dest / 'repository-local', dirs_exist_ok=True)
    shutil.copy2(REPO / 'docker-compose.yml', dest / 'new-docker-compose.yml')
    if (REPO / '.env').exists():
        shutil.copy2(REPO / '.env', dest / 'compose.env')
    print(f'Private backup: {dest}')
    return dest


def apply(home: Path) -> None:
    running = subprocess.check_output(['docker', 'ps', '--format', '{{.Names}}'], text=True).splitlines()
    if 'hermes' in running:
        raise RuntimeError('Stop the Hermes gateway before applying configuration')
    required = [REPO / 'local' / name for name in FILES]
    required.append(REPO / 'profile/skills/journal-capture/SKILL.md')
    if not all(p.is_file() for p in required):
        raise FileNotFoundError('Missing private override or skill; run capture and review first')
    backup(home)
    for name, rel in FILES.items():
        target = home / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / 'local' / name, target)
    target = home / 'profiles/lifeos/skills/productivity/journal-capture/SKILL.md'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / 'profile/skills/journal-capture/SKILL.md', target)
    print('Applied private config and tracked journal skill. Scheduler state and credentials were not replaced.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['capture', 'backup', 'apply'])
    parser.add_argument('--home', type=Path, default=Path.home() / '.hermes')
    args = parser.parse_args()
    {'capture': capture, 'backup': backup, 'apply': apply}[args.action](args.home.resolve())


if __name__ == '__main__':
    main()
