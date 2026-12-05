"""Standalone allowlisted Telegram transport. Enable only AFTER Hermes stops polling this Bot."""
import logging
import os
import time
import uuid
from datetime import datetime, timezone
import requests
from fastapi import HTTPException
from storage import connect
from capture_api import (capture, Capture, confirm, Choice, get_settings, put_settings, Settings,
                         messages, delete_message, OwnerAction)
from capture_logic import COMMANDS, LABELS, command
from knowledge_api import queue_review, ReviewRequest

log = logging.getLogger('lifeos.telegram')
HELP = ('操作方式：\n/diary 日記模式\n/ask 問答模式\n/auto 自動模式\n'
        '/log 內容：單次記錄\n/q 問題：單次問答\n/both 內容：記錄並問答\n'
        '/search 查詢：搜尋紀錄\n/review：選擇回顧\n/mode：目前模式\n'
        '/timezone Asia/Taipei：設定時區\n/undo：選擇紀錄撤銷\n'
        '一般問答原文暫存 7 天，簡短關注主題摘要可長期保留，與日記分開。'
        'Telegram Bot 對話不是端對端加密的秘密聊天。')


class Bot:
    def __init__(self):
        token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
        self.owner = int(os.environ.get('LIFEOS_TELEGRAM_CHAT_ID', '0'))
        if not token or self.owner <= 0:
            raise ValueError('請先設定 Bot token 與單一私訊使用者 ID')
        self.base = 'https://api.telegram.org/bot' + token + '/'
        self.http = requests.Session()

    def api(self, method, **payload):
        response = self.http.post(self.base + method, json=payload, timeout=40)
        # Never log this URL or an HTTP exception string: the path contains the secret.
        result = response.json()
        if response.status_code != 200:
            description = result.get('description', '')
            if method == 'editMessageText' and 'message is not modified' in description:
                return True
            if method == 'answerCallbackQuery' and ('query is too old' in description or 'query ID is invalid' in description):
                return True
            raise RuntimeError('telegram_http_' + str(response.status_code))
        if not result.get('ok'):
            raise RuntimeError('telegram_api_error')
        return result['result']

    def send(self, text, reply=None, keyboard=None):
        # Plain text, never interpret model-generated HTML/Markdown.
        payload = {'chat_id': self.owner, 'text': text[:4000]}
        if reply:
            payload['reply_parameters'] = {'message_id': reply, 'allow_sending_without_reply': False}
        if keyboard:
            payload['reply_markup'] = {'inline_keyboard': keyboard}
        return self.api('sendMessage', **payload)

    def allowed(self, msg):
        return (msg.get('from', {}).get('id') == self.owner and msg.get('chat', {}).get('id') == self.owner
                and msg.get('chat', {}).get('type') == 'private')

    def handle(self, update):
        if 'callback_query' in update:
            return self.callback(update['callback_query'])
        msg = update.get('message')
        if not msg or not self.allowed(msg):
            return
        text = msg.get('text')
        if not text:
            # Never pretend unsupported media was archived.
            self.send('目前此獨立入口尚未保存媒體原檔。請先使用照片網頁保存；語音請附文字內容。', msg['message_id'])
            return
        cmd, body = command(text)
        pref = get_settings(self.owner, self.owner)
        if cmd in ('diary', 'ask', 'auto'):
            put_settings(Settings(user_id=self.owner, chat_id=self.owner, mode=cmd, timezone=pref['timezone']))
            self.send('目前模式：' + LABELS[cmd], msg['message_id'])
            return
        if cmd == 'timezone':
            put_settings(Settings(user_id=self.owner, chat_id=self.owner, mode=pref['mode'], timezone=body))
            self.send('時區已設為 ' + body + '；舊紀錄的時區不會更動。', msg['message_id'])
            return
        if cmd == 'mode':
            self.send('目前模式：' + LABELS[pref['mode']] + '｜時區：' + pref['timezone'], msg['message_id'])
            return
        if cmd in ('help', 'start'):
            self.send(HELP, msg['message_id'])
            return
        if cmd == 'review':
            self.send('請選擇回顧期間（以目前時區的本日所在期間為準）。', msg['message_id'],
                      [[{'text': label, 'callback_data': 'r:' + code} for label, code in
                        [('每日', 'day'), ('每週', 'week'), ('每月', 'month')]]])
            return
        if cmd == 'undo':
            rows = messages(self.owner, self.owner, True, 5)
            if not rows:
                self.send('沒有可撤銷的近期日記。', msg['message_id'])
                return
            self.send('選擇要撤銷的日記；此操作會真正刪除線上原文與相關衍生資料。', msg['message_id'],
                      [[{'text': str(row['recorded_at'])[:16] + ' ' + (row['content'] or '')[:20],
                         'callback_data': 'u:' + row['id'].hex}] for row in rows])
            return
        if cmd and cmd not in ('log', 'q', 'both', 'search'):
            self.send('無法辨識這個指令，請使用 /help。', msg['message_id'])
            return
        result = capture(Capture(user_id=self.owner, chat_id=self.owner, message_id=msg['message_id'],
                                 content=text, recorded_at=datetime.fromtimestamp(msg['date'], timezone.utc)))
        pending = result.get('confirmation')
        if pending and pending['state'] == 'pending':
            key = pending['id'].hex
            self.send('這則訊息要如何處理？確認前不會寫入長期日記。', msg['message_id'],
                      [[{'text': label, 'callback_data': code + ':' + key}] for label, code in
                       [('僅記錄日記', 'j'), ('僅詢問 AI', 'a'), ('記錄並詢問 AI', 'b'), ('取消', 'c')]])
        elif result['message']['journal_authorized']:
            self.send('已接收，待整理｜日記原文已保存。可在網頁查看原文；/undo 可撤銷。', msg['message_id'])
        else:
            self.send('已接收，正在處理；不會自動新增長期日記。', msg['message_id'])

    def callback(self, query):
        msg = query.get('message', {})
        if query.get('from', {}).get('id') != self.owner or msg.get('chat', {}).get('id') != self.owner:
            return
        # Acknowledge early; long local reviews may exceed Telegram callback deadlines.
        self.api('answerCallbackQuery', callback_query_id=query['id'])
        data = query.get('data', '')
        if ':' not in data:
            return
        code, key = data.split(':', 1)
        if code == 'r':
            if key not in ('day', 'week', 'month'):
                return
            pref = get_settings(self.owner, self.owner)
            from zoneinfo import ZoneInfo
            result = queue_review(ReviewRequest(user_id=self.owner, chat_id=self.owner,
                day=datetime.now(ZoneInfo(pref['timezone'])).date(), period=key, timezone=pref['timezone']))
            self.send('回顧已排入背景工作，不影響新訊息接收。可在網頁回顧頁查看結果。')
        elif code in ('j', 'a', 'b', 'c'):
            ident = uuid.UUID(hex=key)
            # Verify original source message as well as operator/chat/pending state.
            with connect() as conn:
                row = conn.execute('''SELECT m.message_id FROM capture_confirmations c
                    JOIN capture_messages m ON m.id=c.message_id WHERE c.id=%s''', (ident,)).fetchone()
            if not row or msg.get('reply_to_message', {}).get('message_id') != row['message_id']:
                self.send('無法核對原始訊息，請重新傳送操作。')
                return
            result = confirm(ident, Choice(user_id=self.owner, chat_id=self.owner,
                             choice={'j': 'journal', 'a': 'ask', 'b': 'both', 'c': 'cancel'}[code]))
            text = {'done': '已確認。日記原文若獲授權已保存，後續整理／回答由背景工作處理。',
                    'cancelled': '已取消，不會新增日記。', 'expired': '確認已逾期，不會自動寫入日記。'}[result['state']]
            self.api('editMessageText', chat_id=self.owner, message_id=msg['message_id'], text=text,
                     reply_markup={'inline_keyboard': []})
        elif code == 'u':
            # Second explicit click prevents a list selection from silently becoming destructive.
            ident = uuid.UUID(hex=key)
            self.send('確定刪除這筆日記與衍生資料？既有備份仍依保留政策到期。', keyboard=[
                [{'text': '確認刪除', 'callback_data': 'd:' + ident.hex}]])
        elif code == 'd':
            result = delete_message(uuid.UUID(hex=key), OwnerAction(user_id=self.owner, chat_id=self.owner, confirm=True))
            self.api('editMessageText', chat_id=self.owner, message_id=msg['message_id'], text=result['notice'],
                     reply_markup={'inline_keyboard': []})

    def deliver(self):
        with connect() as conn:
            rows = conn.execute('''SELECT j.*,m.message_id AS platform_id FROM capture_jobs j
                JOIN capture_messages m ON m.id=j.message_id WHERE j.status='done'
                AND j.operation IN ('answer','search','extract') AND m.user_id=%s AND m.chat_id=%s
                AND NOT EXISTS(SELECT 1 FROM capture_deliveries d WHERE d.job_id=j.id)
                ORDER BY j.available_at LIMIT 10''', (self.owner, self.owner)).fetchall()
        for row in rows:
            if row['operation'] == 'extract':
                text = '已整理｜' + str(len(row['result']['records'])) + ' 筆紀錄。請至網頁檢查日期與分類；原文保持不變。'
            else:
                text = row['result']['text']
                if row['result'].get('sources'):
                    text += '\n\n可查證來源：\n' + '\n'.join(str(s['id']) + '｜' + str(s.get('occurred_date'))
                        for s in row['result']['sources'][:10])
            self.send(text, row['platform_id'])
            with connect() as conn:
                # A crash after Telegram accepts the send can repeat a reply, but cannot repeat journal writes.
                conn.execute('INSERT INTO capture_deliveries(job_id) VALUES (%s) ON CONFLICT DO NOTHING', (row['id'],))

        with connect() as conn:
            reviews = conn.execute('''SELECT j.id,j.result FROM review_jobs j WHERE j.user_id=%s AND j.chat_id=%s
                AND j.notify AND j.status='done' AND NOT EXISTS(SELECT 1 FROM review_deliveries d WHERE d.job_id=j.id)
                ORDER BY j.available_at LIMIT 5''', (self.owner, self.owner)).fetchall()
        for row in reviews:
            self.send(row['result']['text'])
            with connect() as conn:
                conn.execute('INSERT INTO review_deliveries(job_id) VALUES (%s) ON CONFLICT DO NOTHING', (row['id'],))

    def run(self):
        # One process holds a PostgreSQL session advisory lock: no concurrent consumers in this deployment.
        with connect() as guard:
            if not guard.execute('SELECT pg_try_advisory_lock(721013,1) AS ok').fetchone()['ok']:
                raise RuntimeError('已有另一個 LifeOS Bot 執行中')
            self.api('setMyCommands', commands=[{'command': k, 'description': v} for k, v in COMMANDS.items()])
            while True:
                try:
                    guard.execute('SELECT 1')
                    with connect() as conn:
                        row = conn.execute("SELECT value FROM capture_bot_state WHERE name='telegram_offset'").fetchone()
                    offset = row['value'] if row else 0
                    updates = self.api('getUpdates', offset=offset, timeout=20,
                                       allowed_updates=['message', 'callback_query'])
                    for update in updates:
                        try:
                            self.handle(update)
                        except (HTTPException, ValueError) as exc:
                            # Bad input must not block all future updates; never echo private exception text.
                            log.warning('操作未完成：%s', type(exc).__name__)
                            msg = update.get('message', {})
                            if self.allowed(msg):
                                self.send('操作未完成：請檢查指令內容、時區或版本，使用 /help 查看說明。', msg['message_id'])
                        with connect() as conn:
                            conn.execute("""INSERT INTO capture_bot_state(name,value) VALUES ('telegram_offset',%s)
                                ON CONFLICT(name) DO UPDATE SET value=excluded.value""", (update['update_id'] + 1,))
                    self.deliver()
                except Exception as exc:
                    log.warning('Telegram 暫時失敗：%s；稍後重試', type(exc).__name__)
                    time.sleep(5)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    Bot().run()
