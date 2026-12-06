"""Allowlisted Telegram transport; raw writes do not wait for a model."""
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests
from fastapi import HTTPException
from pydantic import ValidationError
from storage import connect
from capture_api import (capture, Capture, confirm, Choice, get_settings, put_settings, Settings,
                         messages, message_detail, save_as_journal, delete_message, OwnerAction)
from capture_logic import COMMANDS, LABELS, command
from knowledge_api import queue_review, ReviewRequest

log = logging.getLogger('lifeos.telegram')
HELP = ('操作方式：\n/diary 日記模式\n/ask 問答模式\n/auto 自動模式\n'
        '/log 內容：單次記錄\n/q 問題：單次問答\n/both 內容：記錄並問答\n'
        '/search 查詢：搜尋紀錄\n/review：選擇回顧\n/mode：目前模式\n'
        '/timezone Europe/Paris：設定時區\n/undo：選擇紀錄撤銷\n'
        '自動模式遇到生活片段時先詢問如何處理；僅問答的內容可另按「新增日記」保存使用者原文。\n'
        '一般問答原文暫存 7 天，簡短關注主題摘要可長期保留，與日記分開。'
        'Telegram Bot 對話不是端對端加密的秘密聊天。')


def text_chunks(text, limit=3800):
    """Telegram limits UTF-16 code units, not Python codepoints; never silently truncate."""
    chunks, current, units = [], [], 0
    for char in text:
        size = 2 if ord(char) > 0xffff else 1
        if units + size > limit:
            chunks.append(''.join(current))
            current, units = [], 0
        current.append(char)
        units += size
    if current:
        chunks.append(''.join(current))
    return chunks or ['（沒有文字內容）']


def journal_keyboard(ident):
    key = uuid.UUID(str(ident)).hex
    return [[{'text': '查看日記原文', 'callback_data': 'v:' + key},
             {'text': '撤銷這筆日記', 'callback_data': 'u:' + key}]]


class TelegramError(RuntimeError):
    def __init__(self, status, description):
        super().__init__('telegram_http_' + str(status))
        self.status = status
        self.description = description


class Bot:
    def __init__(self):
        token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
        self.owner = int(os.environ.get('LIFEOS_TELEGRAM_CHAT_ID', '0'))
        if not token or self.owner <= 0:
            raise ValueError('請先設定 Bot token 與單一私訊使用者 ID')
        self.base = 'https://api.telegram.org/bot' + token + '/'
        self.http = requests.Session()

    def api(self, method, **payload):
        try:
            response = self.http.post(self.base + method, json=payload, timeout=40, allow_redirects=False)
        except requests.RequestException:
            # Even startup failures must not print requests' token-bearing URL in a traceback.
            raise TelegramError(0, 'transport_unavailable') from None
        try:
            result = response.json()
        except ValueError:
            raise TelegramError(response.status_code, 'invalid_response') from None
        if not isinstance(result, dict):
            raise TelegramError(response.status_code, 'invalid_response')
        if response.status_code != 200 or not result.get('ok'):
            description = result.get('description', '')
            if method in ('editMessageText', 'editMessageReplyMarkup') and any(
                    term in description for term in ('message is not modified', 'message to edit not found')):
                return False
            if method == 'answerCallbackQuery' and any(
                    term in description for term in ('query is too old', 'query ID is invalid')):
                return False
            # Never log exception response bodies or URLs; Bot secrets are embedded in URLs.
            raise TelegramError(response.status_code, description)
        return result['result']

    def send(self, text, reply=None, keyboard=None):
        chunks = text_chunks(text)
        sent = None
        for i, chunk in enumerate(chunks):
            payload = {'chat_id': self.owner, 'text': chunk}
            if reply:
                payload['reply_parameters'] = {'message_id': reply, 'allow_sending_without_reply': False}
            if keyboard and i == len(chunks) - 1:
                payload['reply_markup'] = {'inline_keyboard': keyboard}
            try:
                sent = self.api('sendMessage', **payload)
            except TelegramError as exc:
                if reply and exc.status == 400 and any(term in exc.description.lower() for term in
                        ('message to be replied not found', 'reply message not found', 'message to be replied to not found')):
                    payload.pop('reply_parameters', None)
                    sent = self.api('sendMessage', **payload)
                else:
                    raise
        return sent

    def bind(self, sent, source_id, purpose):
        with connect() as conn:
            conn.execute('''INSERT INTO telegram_message_links(chat_id,bot_message_id,message_id,purpose)
                SELECT %s,%s,id,%s FROM capture_messages WHERE id=%s AND user_id=%s AND chat_id=%s
                ON CONFLICT DO NOTHING''',
                (self.owner, sent['message_id'], purpose, source_id, self.owner, self.owner))

    def bound(self, msg, source_id, purpose):
        with connect() as conn:
            return bool(conn.execute('''SELECT 1 FROM telegram_message_links l
                JOIN capture_messages m ON m.id=l.message_id WHERE l.chat_id=%s AND l.bot_message_id=%s
                AND l.message_id=%s AND l.purpose=%s AND m.user_id=%s AND m.chat_id=%s''',
                (self.owner, msg['message_id'], source_id, purpose, self.owner, self.owner)).fetchone())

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
            self.send('選擇要撤銷的日記；之後還需按一次「確認刪除」。', msg['message_id'],
                      [[{'text': str(row['recorded_at'])[:16] + ' ' + (row['content'] or '')[:20],
                         'callback_data': 'u:' + row['id'].hex}] for row in rows])
            return
        if cmd and cmd not in ('log', 'q', 'both', 'search'):
            self.send('無法辨識這個指令，請使用 /help。', msg['message_id'])
            return
        result = capture(Capture(user_id=self.owner, chat_id=self.owner, message_id=msg['message_id'],
                                 content=text, recorded_at=datetime.fromtimestamp(msg['date'], timezone.utc)))
        pending, row = result.get('confirmation'), result['message']
        if pending and pending['state'] == 'pending':
            key = pending['id'].hex
            sent = self.send('這則訊息要如何處理？確認前不會寫入長期日記。', msg['message_id'],
                      [[{'text': label, 'callback_data': code + ':' + key}] for label, code in
                       [('僅記錄日記', 'j'), ('僅詢問 AI', 'a'), ('記錄並詢問 AI', 'b'), ('取消', 'c')]])
            self.bind(sent, row['id'], 'confirm')
        elif row['journal_authorized']:
            self.send('已接收，待整理｜日記原文已保存。', msg['message_id'], journal_keyboard(row['id']))
        else:
            sent = self.send('已接收，正在處理；不會自動新增長期日記。', msg['message_id'],
                [[{'text': '將我的原文新增為日記', 'callback_data': 's:' + row['id'].hex}]])
            self.bind(sent, row['id'], 'save')

    def callback(self, query):
        msg = query.get('message', {})
        if (query.get('from', {}).get('id') != self.owner or msg.get('chat', {}).get('id') != self.owner
                or msg.get('chat', {}).get('type') != 'private'):
            return
        self.api('answerCallbackQuery', callback_query_id=query['id'])
        data = query.get('data', '')
        if ':' not in data:
            return
        code, key = data.split(':', 1)
        if code == 'm':
            if key not in LABELS:
                return
            pref = get_settings(self.owner, self.owner)
            put_settings(Settings(user_id=self.owner, chat_id=self.owner, mode=key, timezone=pref['timezone']))
            self.api('editMessageText', chat_id=self.owner, message_id=msg['message_id'],
                     text='目前模式：' + LABELS[key] + '。使用 /help 查看操作方式。', reply_markup={'inline_keyboard': []})
        elif code == 'r':
            if key not in ('day', 'week', 'month'):
                return
            pref = get_settings(self.owner, self.owner)
            queue_review(ReviewRequest(user_id=self.owner, chat_id=self.owner,
                day=datetime.now(ZoneInfo(pref['timezone'])).date(), period=key, timezone=pref['timezone']))
            self.send('回顧已排入背景工作，不影響新訊息接收。可在網頁回顧頁查看結果。')
        elif code in ('j', 'a', 'b', 'c'):
            ident = uuid.UUID(hex=key)
            with connect() as conn:
                row = conn.execute('SELECT message_id FROM capture_confirmations WHERE id=%s', (ident,)).fetchone()
            if not row or not self.bound(msg, row['message_id'], 'confirm'):
                self.send('無法核對確認按鈕與原始訊息，請重新傳送操作。')
                return
            result = confirm(ident, Choice(user_id=self.owner, chat_id=self.owner,
                             choice={'j': 'journal', 'a': 'ask', 'b': 'both', 'c': 'cancel'}[code]))
            saved = result['state'] == 'done' and result.get('choice') in ('journal', 'both')
            text = ('已記錄日記原文，待整理。' if saved else
                    {'done': '已選擇僅問答，不會新增日記。', 'cancelled': '已取消，不會新增日記。',
                     'expired': '確認已逾期，不會自動寫入日記。'}[result['state']])
            self.api('editMessageText', chat_id=self.owner, message_id=msg['message_id'], text=text,
                     reply_markup={'inline_keyboard': journal_keyboard(row['message_id']) if saved else []})
        elif code == 's':
            ident = uuid.UUID(hex=key)
            if not self.bound(msg, ident, 'save'):
                self.send('無法核對新增日記按鈕，請重新傳送內容。')
                return
            result = save_as_journal(ident, OwnerAction(user_id=self.owner, chat_id=self.owner, confirm=True))
            self.api('editMessageReplyMarkup', chat_id=self.owner, message_id=msg['message_id'],
                     reply_markup={'inline_keyboard': journal_keyboard(ident)})
            if not result['already_saved']:
                self.send('已新增日記原文，待整理。保存的是你的原始輸入，不包含 AI 回答。',
                          keyboard=journal_keyboard(ident))
        elif code == 'v':
            detail = message_detail(uuid.UUID(hex=key), self.owner, self.owner)
            row = detail['message']
            local = row['recorded_at'].astimezone(ZoneInfo(row['timezone']))
            text = '日記原文｜' + local.strftime('%Y-%m-%d %H:%M') + '｜' + row['timezone']
            text += '\n處理狀態：' + {'organized': '已整理', 'pending': '待整理', 'done': '待整理'}.get(row['status'], row['status'])
            text += '\n\n' + (row['content'] or '原文已依保存政策清除')
            if detail['records']:
                text += '\n\n萃取結果（AI 整理，請檢查）：\n' + '\n'.join(
                    str(r['occurred_date'] or '日期待確認') + '｜' + r['content'] for r in detail['records'])
            self.send(text)
        elif code == 'u':
            ident = uuid.UUID(hex=key)
            message_detail(ident, self.owner, self.owner)
            self.send('確定刪除這筆日記與衍生資料？既有備份仍依保留政策到期。', keyboard=[
                [{'text': '確認刪除', 'callback_data': 'd:' + ident.hex}]])
        elif code == 'd':
            result = delete_message(uuid.UUID(hex=key), OwnerAction(user_id=self.owner, chat_id=self.owner, confirm=True))
            self.api('editMessageText', chat_id=self.owner, message_id=msg['message_id'], text=result['notice'],
                     reply_markup={'inline_keyboard': []})

    def deliver(self):
        with connect() as conn:
            rows = conn.execute('''SELECT j.*,m.message_id AS platform_id,m.journal_authorized FROM capture_jobs j
                JOIN capture_messages m ON m.id=j.message_id WHERE j.status='done'
                AND j.operation IN ('answer','search','extract') AND m.user_id=%s AND m.chat_id=%s
                AND NOT EXISTS(SELECT 1 FROM capture_deliveries d WHERE d.job_id=j.id)
                ORDER BY j.available_at,j.id LIMIT 10''', (self.owner, self.owner)).fetchall()
        for row in rows:
            try:
                keyboard = journal_keyboard(row['message_id']) if row['journal_authorized'] else [
                    [{'text': '將我的原文新增為日記', 'callback_data': 's:' + row['message_id'].hex}]]
                if row['operation'] == 'extract':
                    text = '已整理｜' + str(len(row['result']['records'])) + ' 筆紀錄。請檢查日期與分類；原文保持不變。'
                else:
                    text = row['result']['text']
                    if row['result'].get('sources'):
                        text += '\n\n可查證來源：\n' + '\n'.join(str(s['id']) + '｜' + str(s.get('occurred_date'))
                            for s in row['result']['sources'][:10])
                sent = self.send(text, row['platform_id'], keyboard)
                if not row['journal_authorized']:
                    self.bind(sent, row['message_id'], 'save')
                with connect() as conn:
                    # Ambiguous send success may repeat a reply, never a journal write.
                    conn.execute('INSERT INTO capture_deliveries(job_id) VALUES (%s) ON CONFLICT DO NOTHING', (row['id'],))
            except Exception as exc:
                log.warning('回覆傳送暫時失敗：%s', type(exc).__name__)
        with connect() as conn:
            failed = conn.execute('''SELECT j.id,j.operation,m.message_id AS platform_id,m.journal_authorized
                FROM capture_jobs j JOIN capture_messages m ON m.id=j.message_id
                WHERE j.status='failed' AND j.operation IN ('extract','answer','search')
                AND m.user_id=%s AND m.chat_id=%s AND NOT EXISTS
                (SELECT 1 FROM telegram_failure_notices n WHERE n.job_id=j.id) LIMIT 10''',
                (self.owner, self.owner)).fetchall()
        for row in failed:
            text = ('日記原文仍已保存，但 AI 整理或問答暫時失敗。' if row['journal_authorized'] else
                    '問答處理暫時失敗；沒有自動新增日記。')
            self.send(text + '可至日記網頁「處理工作」查看並重試。', row['platform_id'])
            with connect() as conn:
                conn.execute('INSERT INTO telegram_failure_notices(job_id) VALUES (%s) ON CONFLICT DO NOTHING', (row['id'],))
        with connect() as conn:
            reviews = conn.execute('''SELECT j.id,j.result FROM review_jobs j WHERE j.user_id=%s AND j.chat_id=%s
                AND j.notify AND j.status='done' AND NOT EXISTS(SELECT 1 FROM review_deliveries d WHERE d.job_id=j.id)
                ORDER BY j.available_at LIMIT 5''', (self.owner, self.owner)).fetchall()
        for row in reviews:
            self.send(row['result']['text'])
            with connect() as conn:
                conn.execute('INSERT INTO review_deliveries(job_id) VALUES (%s) ON CONFLICT DO NOTHING', (row['id'],))

    def run(self):
        with connect() as guard:
            guard.autocommit = True
            if not guard.execute('SELECT pg_try_advisory_lock(721013,1) AS ok').fetchone()['ok']:
                raise RuntimeError('已有另一個 LifeOS Bot 執行中')
            self.api('getMe')
            if self.api('getWebhookInfo').get('url'):
                raise RuntimeError('Bot 仍設定 webhook，請先明確切換；不自動丟棄待處理訊息')
            self.api('setMyCommands', commands=[{'command': k, 'description': v} for k, v in COMMANDS.items()])
            log.info('LifeOS Telegram 獨立入口已啟動')
            while True:
                # Lost advisory-lock connection is fatal: exit and let the supervisor reacquire it.
                guard.execute('SELECT 1')
                try:
                    with connect() as conn:
                        row = conn.execute("SELECT value FROM capture_bot_state WHERE name='telegram_offset'").fetchone()
                    updates = self.api('getUpdates', offset=row['value'] if row else 0, timeout=10,
                                       allowed_updates=['message', 'callback_query'])
                    for update in updates:
                        try:
                            self.handle(update)
                        except (HTTPException, ValueError, ValidationError) as exc:
                            log.warning('操作未完成：%s', type(exc).__name__)
                            msg = update.get('message', {})
                            if self.allowed(msg):
                                detail = exc.detail if isinstance(exc, HTTPException) else '請檢查指令內容與 IANA 時區。'
                                self.send('操作未完成：' + str(detail), msg['message_id'])
                            elif update.get('callback_query', {}).get('from', {}).get('id') == self.owner:
                                self.send('操作未完成或原文已到期，請重新傳送內容或查看網頁。')
                        with connect() as conn:
                            conn.execute("""INSERT INTO capture_bot_state(name,value) VALUES ('telegram_offset',%s)
                                ON CONFLICT(name) DO UPDATE SET value=excluded.value""", (update['update_id'] + 1,))
                    with connect() as conn:
                        conn.execute("""INSERT INTO capture_bot_state(name,value) VALUES ('telegram_last_poll',%s)
                            ON CONFLICT(name) DO UPDATE SET value=excluded.value""", (int(time.time()),))
                    self.deliver()
                except Exception as exc:
                    log.warning('Telegram 暫時失敗：%s；稍後重試', type(exc).__name__)
                    time.sleep(5)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    Bot().run()
