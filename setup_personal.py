#!/usr/bin/env python3
"""準備獨立 Telegram 入口的私有設定。預設只預覽，不啟停服務、不發送訊息。

切換前先備份資料庫並停止舊接收器；--apply 備份後停用使用同一 token
的 Hermes profiles，並配置 core/.env。之後須重啟 Hermes 才真正停止舊 polling。
--rollback 僅回復設定；使用前必須先停止新 telegram 服務。
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import sys
from zoneinfo import ZoneInfo
import yaml
from setup_telegram import env_values, replace_env

ROOT = Path(__file__).resolve().parent


def prepare(root=ROOT):
    root = root.resolve()
    private = env_values(root / '.env')
    token, owner = private.get('TELEGRAM_BOT_TOKEN', ''), private.get('TELEGRAM_CHAT_ID', '')
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+', token) or not owner.isdigit() or int(owner) <= 0:
        raise ValueError('請先私下設定有效的 Bot token 與私訊使用者 ID')
    if owner == token.split(':', 1)[0]:
        raise ValueError('使用者 ID 不可填成 Bot ID')
    home = Path(private['HERMES_HOME_HOST']).resolve()
    if home.is_relative_to(root):
        raise ValueError('Hermes home 與備份不可放在公開儲存庫內')
    core_path = root / 'core' / '.env'
    current = env_values(core_path)
    if current.get('LIFEOS_TELEGRAM_CHAT_ID', owner) != owner:
        raise ValueError('新舊私訊使用者 ID 不一致，請先人工核對')
    profile = home / 'profiles' / 'lifeos'
    profile_cfg = yaml.safe_load((profile / 'config.yaml').read_text(encoding='utf-8-sig')) or {}
    zone = current.get('LIFEOS_DEFAULT_TIMEZONE') or profile_cfg.get('timezone') or 'Asia/Taipei'
    ZoneInfo(zone)
    updates = {}
    for base in [home, *sorted((home / 'profiles').glob('*'))]:
        if not base.is_dir() or not (base / '.env').exists():
            continue
        values = env_values(base / '.env')
        if values.get('TELEGRAM_BOT_TOKEN') != token:
            continue
        path = base / 'config.yaml'
        cfg = yaml.safe_load(path.read_text(encoding='utf-8-sig')) or {} if path.exists() else {}
        telegram = cfg.setdefault('platforms', {}).setdefault('telegram', {})
        telegram['enabled'] = False
        telegram['gateway_restart_notification'] = False
        updates[path] = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False)
    if not updates:
        raise ValueError('找不到使用此 Bot 的既有 Hermes profile；禁止猜測切換對象')
    updates[core_path] = replace_env(core_path.read_text(encoding='utf-8-sig'), {
        'TELEGRAM_BOT_TOKEN': token, 'LIFEOS_TELEGRAM_CHAT_ID': owner,
        'LIFEOS_DEFAULT_TIMEZONE': zone})
    return home, updates, zone


def apply(root=ROOT):
    home, updates, zone = prepare(root)
    backup = home / 'backups' / ('personal-cutover-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ'))
    backup.mkdir(parents=True, exist_ok=False)
    manifest = []
    for i, path in enumerate(updates):
        name = f'{i:02d}.private-backup'
        existed = path.exists()
        if existed:
            shutil.copy2(path, backup / name)
        manifest.append({'path': str(path), 'backup': name, 'existed': existed})
    (backup / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        for path, content in updates.items():
            path.write_text(content, encoding='utf-8')
    except Exception:
        rollback(backup, root)
        raise
    return backup, zone


def rollback(backup, root=ROOT):
    root = root.resolve()
    private = env_values(root / '.env')
    home = Path(private['HERMES_HOME_HOST']).resolve()
    backup = backup.resolve()
    if not backup.is_relative_to(home / 'backups'):
        raise ValueError('只允許使用私有 Hermes backups 內的備份')
    manifest = json.loads((backup / 'manifest.json').read_text(encoding='utf-8'))
    for item in manifest:
        path = Path(item['path']).resolve()
        if not (path == root / 'core' / '.env' or (path.is_relative_to(home) and path.name == 'config.yaml')):
            raise ValueError('備份含非預期的目的路徑')
        source = (backup / item['backup']).resolve()
        if not source.is_relative_to(backup):
            raise ValueError('備份檔案路徑不合法')
    for item in manifest:
        path = Path(item['path'])
        if item['existed']:
            shutil.copy2(backup / item['backup'], path)
        else:
            path.unlink(missing_ok=True)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--apply', action='store_true')
    group.add_argument('--rollback', type=Path)
    args = parser.parse_args()
    if args.rollback:
        rollback(args.rollback)
        print('私有設定已回復；請在新接收器停止後重啟 Hermes。')
    elif args.apply:
        backup, zone = apply()
        print('設定已備份並套用；憑證不會輸出。私有備份：', backup)
        print('沿用時區：', zone)
        print('尚未啟停服務。必須先重啟 Hermes 停止舊 polling，再啟動新 telegram。')
    else:
        _, updates, zone = prepare()
        print('只預覽：將備份並更新', len(updates), '份私有設定；沿用時區：', zone)
        print('不發送訊息、不修改資料庫、不啟停服務；使用 --apply 才套用。')


if __name__ == '__main__':
    main()
