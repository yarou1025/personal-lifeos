"""Mocked Telegram transport: no real Bot, credentials, IDs or messages."""
import os
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch
from telegram_bot import Bot


class TelegramTests(unittest.TestCase):
    def bot(self):
        with patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': '123:fictional', 'LIFEOS_TELEGRAM_CHAT_ID': '456'}):
            return Bot()

    def message(self, content):
        return {'message': {'message_id': 3, 'date': 1796472000, 'from': {'id': 456},
                            'chat': {'id': 456, 'type': 'private'}, 'text': content}}

    def test_denies_non_owner(self):
        bot = self.bot()
        message = self.message('/log 私人內容')
        message['message']['from']['id'] = 999
        with patch.object(bot, 'send') as send, patch('telegram_bot.capture') as capture:
            bot.handle(message)
            send.assert_not_called()
            capture.assert_not_called()

    def test_confirmation_data_short_and_no_raw_content(self):
        bot = self.bot()
        with patch('telegram_bot.get_settings', return_value={'mode': 'auto', 'timezone': 'Asia/Taipei'}), \
             patch('telegram_bot.capture', return_value={'confirmation': {'id': uuid.uuid4(), 'state': 'pending'}}), \
             patch.object(bot, 'send') as send:
            bot.handle(self.message('敏感原文，不應出現在 callback_data'))
            keyboard = send.call_args.args[2]
            for row in keyboard:
                self.assertLessEqual(len(row[0]['callback_data'].encode()), 64)
                self.assertNotIn('敏感', row[0]['callback_data'])

    def test_review_is_queued_not_run_in_capture_loop(self):
        bot = self.bot()
        query = {'id': 'fictional-query', 'from': {'id': 456},
                 'message': {'chat': {'id': 456}}, 'data': 'r:week'}
        with patch.object(bot, 'api'), patch.object(bot, 'send'), \
             patch('telegram_bot.get_settings', return_value={'timezone': 'Asia/Taipei'}), \
             patch('telegram_bot.queue_review', return_value={'status': 'pending'}) as queue:
            bot.callback(query)
            queue.assert_called_once()

    def test_media_is_not_falsely_reported_saved(self):
        bot = self.bot()
        update = self.message('ignored')
        del update['message']['text']
        with patch.object(bot, 'send') as send:
            bot.handle(update)
            self.assertIn('尚未保存媒體原檔', send.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
