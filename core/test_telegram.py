"""Mocked Telegram transport: no real Bot, credentials, IDs or messages."""
import os
import unittest
import uuid
from datetime import datetime, timezone
from unittest.mock import patch
from telegram_bot import Bot, TelegramError, text_chunks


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
             patch('telegram_bot.capture', return_value={'message': {'id': uuid.uuid4()},
                 'confirmation': {'id': uuid.uuid4(), 'state': 'pending'}}), \
             patch.object(bot, 'bind'), patch.object(bot, 'send') as send:
            bot.handle(self.message('敏感原文，不應出現在 callback_data'))
            keyboard = send.call_args.args[2]
            for row in keyboard:
                self.assertLessEqual(len(row[0]['callback_data'].encode()), 64)
                self.assertNotIn('敏感', row[0]['callback_data'])

    def test_review_is_queued_not_run_in_capture_loop(self):
        bot = self.bot()
        query = {'id': 'fictional-query', 'from': {'id': 456},
                 'message': {'chat': {'id': 456, 'type': 'private'}}, 'data': 'r:week'}
        with patch.object(bot, 'api'), patch.object(bot, 'send'), \
             patch('telegram_bot.get_settings', return_value={'timezone': 'Asia/Taipei'}), \
             patch('telegram_bot.queue_review', return_value={'status': 'pending'}) as queue:
            bot.callback(query)
            queue.assert_called_once()

    def test_network_failure_does_not_expose_bot_token(self):
        import requests
        bot = self.bot()
        with patch.object(bot.http, 'post', side_effect=requests.ConnectionError(
                'connection failed: https://api.telegram.org/bot123:fictional/getMe')):
            with self.assertRaises(TelegramError) as caught:
                bot.api('getMe')
            self.assertNotIn('fictional', str(caught.exception))
            self.assertTrue(caught.exception.__suppress_context__)

    def test_long_replies_are_split_without_losing_text(self):
        text = '跑步🙂' * 3000
        chunks = text_chunks(text)
        self.assertEqual(''.join(chunks), text)
        self.assertTrue(all(len(c.encode('utf-16-le')) // 2 <= 3800 for c in chunks))
        bot = self.bot()
        with patch.object(bot, 'api', return_value={'message_id': 9}) as api:
            bot.send(text, reply=3, keyboard=[[{'text': '查看', 'callback_data': 'v:test'}]])
            self.assertEqual(''.join(c.kwargs['text'] for c in api.call_args_list), text)
            self.assertNotIn('reply_markup', api.call_args_list[0].kwargs)
            self.assertIn('reply_markup', api.call_args_list[-1].kwargs)

    def test_deleted_telegram_source_does_not_block_reply(self):
        bot = self.bot()
        with patch.object(bot, 'api', side_effect=[TelegramError(400, 'Bad Request: message to be replied not found'),
                                                 {'message_id': 99}]) as api:
            bot.send('原文仍在資料庫', reply=3)
            self.assertNotIn('reply_parameters', api.call_args_list[-1].kwargs)

    def test_ask_acknowledgement_already_offers_diary_button(self):
        bot = self.bot()
        ident = uuid.uuid4()
        with patch('telegram_bot.get_settings', return_value={'mode': 'ask', 'timezone': 'Europe/Paris'}), \
             patch('telegram_bot.capture', return_value={'message': {'id': ident, 'journal_authorized': False}}), \
             patch.object(bot, 'bind') as bind, patch.object(bot, 'send', return_value={'message_id': 99}) as send:
            bot.handle(self.message('/q 虛構跑步問題'))
            self.assertEqual(send.call_args.args[2][0][0]['callback_data'], 's:' + ident.hex)
            bind.assert_called_once_with({'message_id': 99}, ident, 'save')

    def test_media_is_not_falsely_reported_saved(self):
        bot = self.bot()
        update = self.message('ignored')
        del update['message']['text']
        with patch.object(bot, 'send') as send:
            bot.handle(update)
            self.assertIn('尚未保存媒體原檔', send.call_args.args[0])


def check_telegram_database(runtime_connect, owner):
    """Real isolated SQL + mocked Telegram: confirmation/save/view end-to-end."""
    import capture_api as api
    calls, sends = [], []
    counter = 20000

    def send(text, reply=None, keyboard=None):
        nonlocal counter
        counter += 1
        sends.append((text, reply, keyboard, counter))
        return {'message_id': counter}

    def incoming(mid, text):
        return {'message': {'message_id': mid, 'date': 1796472000, 'text': text,
                            'from': {'id': owner}, 'chat': {'id': owner, 'type': 'private'}}}

    def callback(data, mid):
        return {'id': 'synthetic-query', 'from': {'id': owner}, 'data': data,
                'message': {'message_id': mid, 'chat': {'id': owner, 'type': 'private'}}}

    with patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': '123:fictional'}), \
         patch('telegram_bot.connect', runtime_connect):
        bot = Bot()
        with patch.object(bot, 'send', side_effect=send), patch.object(bot, 'api',
                side_effect=lambda method, **kwargs: calls.append((method, kwargs)) or True):
            bot.handle(incoming(1000, '/auto'))
            original = '今天跑了 26 公里，感覺有點多（虛構測試）'
            bot.handle(incoming(1001, original))
            prompt_id = sends[-1][3]
            with runtime_connect() as conn:
                row = conn.execute('''SELECT m.*,c.id AS confirmation FROM capture_messages m
                    JOIN capture_confirmations c ON c.message_id=m.id WHERE m.message_id=1001''').fetchone()
                assert not row['journal_authorized']
            # Wrong button-message association cannot authorize a journal.
            bot.callback(callback('j:' + row['confirmation'].hex, prompt_id + 100))
            with runtime_connect() as conn:
                assert not conn.execute('SELECT journal_authorized FROM capture_messages WHERE id=%s',
                                        (row['id'],)).fetchone()['journal_authorized']
            # No reply_to_message metadata is supplied: durable backend binding is sufficient.
            bot.callback(callback('j:' + row['confirmation'].hex, prompt_id))
            bot.callback(callback('j:' + row['confirmation'].hex, prompt_id))
            detail = api.message_detail(row['id'], owner, owner)
            assert detail['message']['journal_authorized'] and detail['message']['content'] == original
            with runtime_connect() as conn:
                assert conn.execute('SELECT count(*) AS n FROM capture_jobs WHERE message_id=%s',
                                    (row['id'],)).fetchone()['n'] == 1
            bot.callback(callback('v:' + row['id'].hex, prompt_id))
            assert original in sends[-1][0]
            bot.handle(incoming(1002, '/ask'))
            bot.handle(incoming(1003, '/q 虛構問題：跑步後如何休息？'))
            save_button_id = sends[-1][3]
            with runtime_connect() as conn:
                ask = conn.execute('SELECT * FROM capture_messages WHERE message_id=1003').fetchone()
                assert not ask['journal_authorized']
            bot.callback(callback('s:' + ask['id'].hex, save_button_id))
            count = len(sends)
            bot.callback(callback('s:' + ask['id'].hex, save_button_id))
            assert len(sends) == count  # Same click does not create duplicate confirmations.
            assert api.get_settings(owner, owner)['mode'] == 'ask'
            detail = api.message_detail(ask['id'], owner, owner)
            assert detail['message']['content'] == '/q 虛構問題：跑步後如何休息？'
            assert detail['message']['journal_authorized'] and detail['message']['expires_at'] is None
            with runtime_connect() as conn:
                assert conn.execute("SELECT count(*) AS n FROM capture_jobs WHERE message_id=%s AND operation='extract'",
                                    (ask['id'],)).fetchone()['n'] == 1
            # Expired raw input cannot be rescued into memory after the retention deadline.
            bot.handle(incoming(1004, '/q 虛構逾期問題'))
            save_button_id = sends[-1][3]
            with runtime_connect() as conn:
                expired = conn.execute("UPDATE capture_messages SET expires_at=now()-interval '1 second' WHERE message_id=1004 RETURNING id").fetchone()['id']
            from fastapi import HTTPException
            try:
                bot.callback(callback('s:' + expired.hex, save_button_id))
                raise AssertionError('Expired input saved as journal')
            except HTTPException as exc:
                assert exc.status_code == 410
            print('PASS: Telegram route → durable buttons → explicit journal save → raw view; ask promotion, dedup and expiry')


if __name__ == '__main__':
    unittest.main()
