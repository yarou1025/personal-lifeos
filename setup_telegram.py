#!/usr/bin/env python3
"""Configure Telegram on the existing private LifeOS Hermes profile.

Reads TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID from ignored repository .env.
Never prints credentials. Defaults to preview; --apply backs up before writing.
Positive private-chat IDs only: group IDs cannot be used as sender allowlists.
Requires PyYAML (already available in the installed Hermes Python environment).
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import yaml

ROOT = Path(__file__).resolve().parent


def env_values(path):
    result = {}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        result[key.strip()] = value.strip().strip('\"\'')
    return result


def replace_env(original, values):
    lines = original.splitlines()
    result = []
    for line in lines:
        key = line.split('=', 1)[0].strip() if '=' in line else ''
        if key not in values:
            result.append(line)
    result.extend(f'{key}={value}' for key, value in values.items())
    return '\n'.join(result) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    settings = env_values(ROOT / '.env')
    token = settings.get('TELEGRAM_BOT_TOKEN', '')
    owner = settings.get('TELEGRAM_CHAT_ID', '')
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+', token):
        raise SystemExit('Missing or invalid TELEGRAM_BOT_TOKEN')
    if not owner.isdigit() or int(owner) <= 0 or owner == token.split(':', 1)[0]:
        raise SystemExit('TELEGRAM_CHAT_ID must be your positive private-chat user ID, not a bot/group ID')
    home = Path(settings['HERMES_HOME_HOST'])
    profile = home / 'profiles/lifeos'
    config_path = profile / 'config.yaml'
    env_path = profile / '.env'
    config = yaml.safe_load(config_path.read_text(encoding='utf-8')) or {}
    platforms = config.setdefault('platforms', {})
    telegram = platforms.setdefault('telegram', {})
    telegram['enabled'] = True
    telegram['gateway_restart_notification'] = False
    extra = telegram.setdefault('extra', {})
    extra.update({'allow_from': [owner], 'group_allow_from': [],
                  'dm_policy': 'allowlist', 'group_policy': 'disabled'})
    private_env = env_path.read_text(encoding='utf-8-sig') if env_path.exists() else ''
    private_env = replace_env(private_env, {
        'TELEGRAM_BOT_TOKEN': token,
        'TELEGRAM_ALLOWED_USERS': owner,
        'TELEGRAM_HOME_CHANNEL': owner,
        'TELEGRAM_ALLOW_ALL_USERS': 'false',
    })
    print('Target profile: lifeos; private sender allowlist: 1; groups: disabled')
    if not args.apply:
        print('Preview only. Use --apply to back up and configure, then restart Hermes.')
        return
    backup = home / 'backups' / ('telegram-setup-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ'))
    backup.mkdir(parents=True, exist_ok=False)
    for path in (config_path, env_path):
        if path.exists():
            shutil.copy2(path, backup / path.name)
    # Preserve a private credential/config backup outside the repository.
    env_path.write_text(private_env, encoding='utf-8')
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding='utf-8')
    print('Configured. Private backup:', backup)
    print('Restart Hermes to activate; no Telegram message has been sent.')


if __name__ == '__main__':
    main()
