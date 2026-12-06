"""Synthetic private configs only; never reads real Bot credentials."""
import tempfile
from pathlib import Path
import unittest
import yaml
from setup_personal import prepare, apply, rollback
from setup_telegram import env_values


class CutoverSetupTests(unittest.TestCase):
    def fixture(self, base):
        root, home = base / 'repo', base / 'private-hermes'
        (root / 'core').mkdir(parents=True)
        profile = home / 'profiles' / 'lifeos'
        profile.mkdir(parents=True)
        (root / '.env').write_text('TELEGRAM_BOT_TOKEN=123:fictional-token\nTELEGRAM_CHAT_ID=456\nHERMES_HOME_HOST=' + home.as_posix() + '\n', encoding='utf-8')
        (root / 'core' / '.env').write_text('LIFEOS_API_TOKEN=fictional-private-token\nLIFEOS_TELEGRAM_CHAT_ID=456\n', encoding='utf-8')
        (profile / '.env').write_text('TELEGRAM_BOT_TOKEN=123:fictional-token\n', encoding='utf-8')
        (profile / 'config.yaml').write_text('timezone: Europe/Paris\nplatforms:\n  telegram:\n    enabled: true\n  whatsapp:\n    enabled: true\n', encoding='utf-8')
        return root, home, profile

    def test_preview_apply_and_exact_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            root, home, profile = self.fixture(Path(temp))
            config = (profile / 'config.yaml').read_bytes()
            core_env = (root / 'core' / '.env').read_bytes()
            _, updates, zone = prepare(root)
            self.assertEqual(zone, 'Europe/Paris')
            self.assertEqual((profile / 'config.yaml').read_bytes(), config)
            self.assertFalse((home / 'backups').exists())
            backup, _ = apply(root)
            cfg = yaml.safe_load((profile / 'config.yaml').read_text(encoding='utf-8'))
            self.assertFalse(cfg['platforms']['telegram']['enabled'])
            self.assertTrue(cfg['platforms']['whatsapp']['enabled'])
            private = env_values(root / 'core' / '.env')
            self.assertEqual(private['LIFEOS_API_TOKEN'], 'fictional-private-token')
            self.assertEqual(private['LIFEOS_DEFAULT_TIMEZONE'], 'Europe/Paris')
            rollback(backup, root)
            self.assertEqual((profile / 'config.yaml').read_bytes(), config)
            self.assertEqual((root / 'core' / '.env').read_bytes(), core_env)

    def test_mismatched_owner_aborts_without_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            root, _, profile = self.fixture(Path(temp))
            (root / 'core' / '.env').write_text('LIFEOS_TELEGRAM_CHAT_ID=999\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                apply(root)
            self.assertTrue(yaml.safe_load((profile / 'config.yaml').read_text())['platforms']['telegram']['enabled'])

    def test_unknown_bot_and_bad_rollback_path_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root, _, profile = self.fixture(Path(temp))
            with self.assertRaises(ValueError):
                rollback(root, root)
            (profile / '.env').write_text('TELEGRAM_BOT_TOKEN=789:other\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                prepare(root)


if __name__ == '__main__':
    unittest.main()
