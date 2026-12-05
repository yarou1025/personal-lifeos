# LifeOS PostgreSQL migration — Journal MVP

## Implemented 2026-10-25

The existing Hermes/Ollama/WhatsApp Compose stack is unchanged. `core/compose.yml`
starts an independent `lifeos-core` project; never use `down -v` on either project.
This is the first data migration, NOT a completed Telegram cutover or continuous sync.

- PostgreSQL 17 with persistent Docker volume; no published database port.
- Alembic schema migrations and separate owner/runtime database credentials.
- FastAPI authenticated with a bearer token, bound to `127.0.0.1:8010`.
- Streamlit at <http://127.0.0.1:8501>, requiring the user to enter the API token.
- `/events`, `/journal`, journal revisions, JSON export, original-source lookup.
- Source-preserving import, private SQLite snapshots, file hashes, transactional import.
- PostgreSQL custom-format dumps and restore verification into a disposable database.

API runtime can SELECT/INSERT records and update only journal text. It cannot
DELETE records, modify raw text or manage the schema. Owner credentials are only
provided to PostgreSQL, schema setup and explicitly invoked migration tools;
Hermes has not been given any new database credentials or API token.

## Initial import results

| Source | Count | Treatment |
| --- | ---: | --- |
| WhatsApp archive | 382 | Raw events, not AI-written journal entries |
| SQLite journal entries | 15 | Raw source events + 15 linked journal entries |
| Daily state | 32 | Historical raw state |
| Inbox | 1 | Historical raw state |
| Memories | 2 | Historical raw records, not verified facts |
| Pending notes | 1 | Still pending, not promoted to approved notes |
| Journal/notes/legacy files | 18 | Unreviewed source documents |
| **Total raw events** | **451** | |

Two consecutive imports produced the same counts. Monthly legacy diaries and
financial CSV files remain whole source documents. They are not automatically
split into dates, classified as completed activities, or turned into financial
transactions. Files overlapping SQLite journals remain source artifacts, not
extra journal entries. A future reviewed conversion can link derived records to
these artifacts. File snapshots retain exact bytes; undecodable files remain
binary artifacts rather than corrupted text. Original databases and files have
not been moved/deleted/rewritten. WhatsApp archive protects only persisted user
text, not media binaries or missed inbound messages.

## Open Dashboard

From the repository in PowerShell:

```powershell
Start-Process http://127.0.0.1:8501
# Copy only the token locally; do not post it in chat, logs or screenshots.
$line = Get-Content .\core\.env | Where-Object { $_ -like 'LIFEOS_API_TOKEN=*' }
($line -split '=', 2)[1] | Set-Clipboard
```

Paste into the Dashboard sidebar, then clear your clipboard. Journal view shows
15 structured journals. Raw events view includes WhatsApp history and old source
documents. Search and pagination work in both views. Journal edits require a
checkbox and retain the previous version; original raw input is unchanged.

The UI has only journal/history/export views, not the complete planned Today,
Goals, Habits, Reviews or Settings pages. Tokens are per Streamlit session, not
stored in the browser intentionally. There is no shared cross-user content cache.
Do not expose this HTTP interface publicly. Tailscale/HTTPS, rate limiting,
identity-based auth and encrypted off-device backups remain future work.

## Operations

Private values are in ignored `core/.env`, which is also excluded from the Docker
build context. For a new installation copy `core/.env.example` and generate three
independent secrets. Runtime password must be 64 hexadecimal characters. Do not
change only `.env` passwords on an initialized database: database role password
rotation must be coordinated separately.

```powershell
docker compose -f core/compose.yml up -d --build
docker compose -f core/compose.yml ps
# Inventory + private snapshot only:
docker compose -f core/compose.yml run --rm --build migrate
# Explicit transactional import:
docker compose -f core/compose.yml run --rm migrate python migrate.py --apply
```

Import snapshots are outside Git under the directory configured by
`LIFEOS_MIGRATION_BACKUPS`. Each has source SQLite snapshots, legacy files,
`manifest.json` and `report.json`. SQLite uses the backup API and integrity checks.
Source files are copied, not locked; run at a quiet time if files are being edited.
The two SQLite snapshots are individually consistent, not a cross-database atomic
snapshot. The archive is the existing independent archive, not live Hermes history.

The importer uses `(source, external_id)` deduplication, preserving identical
messages with different source IDs. Changed contents for an existing ID abort the
transaction rather than silently replacing originals. Legacy files use path +
content hash, so a changed document is a new source version. Changed SQLite state
requires explicit reconciliation before a later import; this is deliberately not
an unattended synchronization service.

### Backup and restore verification

```powershell
python core/backup.py --directory "$env:USERPROFILE\.hermes\backups\lifeos-core-postgres" --verify
```

This writes a binary-safe `pg_dump -Fc` and SHA-256 metadata. `--verify` restores
into a new random database, prints event/journal counts, then drops ONLY that
verification database. It never replaces the active database. Restore was tested
with 451 events / 15 journals. This is a same-host backup, **not encrypted and not
off-device**. Copy to encrypted independent storage and verify retention separately.
Full host-loss recovery also needs private configuration, role provisioning and
the original source/media backups. These dumps do not include PostgreSQL global
roles; provision the owner/runtime roles before restoration on a fresh cluster.

To roll back this experimental core, stop only the new project:

```powershell
docker compose -f core/compose.yml stop
```

The original WhatsApp services and source data remain available. Any future
new-only journal entries must be exported before discarding the new database.

## API and validation

All data routes require `Authorization: Bearer <LIFEOS_API_TOKEN>`.

- `POST /events`: `source` (`telegram`/`manual`), `external_id`, `raw_text`, `occurred_at`
  (timezone-aware ISO timestamp). Existing IDs with changed text return 409.
- `POST /journal`: `source_event_id`, `entry_date`, `text`. One journal per event.
- `GET /journal?from=YYYY-MM-DD&to=YYYY-MM-DD&q=...&limit=100&offset=0`
- `PATCH /journal/{id}`: `text`, `expected_text`, `confirm: true`.
- `GET /events?source=whatsapp&q=...&limit=100&offset=0`
- `GET /export`: consistent JSON snapshot of raw events, journals and revisions.
- `GET /health`: authenticated database connectivity probe.

Timestamps are PostgreSQL `timestamptz`; historical dates retain Europe/Paris
semantics. No missing document dates are invented. Metrics/SQL totals, tasks,
goals, milestone/review tables and Markdown export are not implemented yet.

```powershell
python -m unittest -v test_archive test_state test_manage
python -m unittest discover -s core -p test_migrate.py -v
docker compose -f core/compose.yml run --rm --build schema python test_database.py
```

The integration test creates and drops a uniquely named temporary database; it
never inserts synthetic journals into the real database. Coverage includes schema,
event/journal deduplication, conflict rejection, revisions and original retention.
HTTP auth, real import counts, runtime deletion denial, export, Dashboard HTTP
availability and backup restore were also checked on deployment. Browser editing
and Telegram end-to-end delivery have not been verified.

## Telegram: next gate before cutover

Logging into <https://web.telegram.org/a/> signs into your personal account only;
it does not create a Bot or authorize this coding session to control the browser.

1. Open the official `@BotFather` inside Telegram and use `/newbot`.
2. Keep the token private; enter it only into local Hermes gateway setup/config.
3. Configure a numeric Telegram user-ID allowlist before enabling data access.
4. Confirm installed Hermes Telegram gateway configuration against its own version
   of the official documentation; do not guess config keys.
5. Connect Hermes to Ollama and verify a user-approved inbound/outbound message.
6. Add restricted LifeOS tools for event capture, journal creation and querying;
   Hermes must receive only the limited API credential, never owner SQL credentials.
7. Verify event capture/retries independently of model success before retiring
   WhatsApp input. Verify offline/recovery behavior and existing cron routing.

During the initial data migration no Telegram token was inspected, no Bot was
created, no Telegram messages were sent, and WhatsApp/cron configuration was unchanged.

### Telegram gateway setup (2026-10-25, subsequent step)

`setup_telegram.py --apply` now reads the user's `TELEGRAM_BOT_TOKEN` and
`TELEGRAM_CHAT_ID` from ignored repository-root `.env` and configures only the
private `lifeos` profile. The core `.env` is unrelated and does not need Telegram
credentials. The helper backs up profile `.env` and `config.yaml` under the private
Hermes `backups/telegram-setup-*` directory before changing them. Restart Hermes
with `docker compose restart hermes` after applying.

The profile has a one-user DM allowlist, empty group sender allowlist, disabled
group policy, and disabled Telegram startup notifications. Token validation via
`getMe` succeeded. After restart, gateway logs confirmed `telegram connected
(profile: lifeos)` in polling mode. No test message was sent. `getChat` for the
provided private chat ID returned `chat not found`; the user must open the Bot and
press Start, then confirm their ID if it still fails. Bot connection is verified;
actual authorized inbound/outbound conversation is not yet verified.

This connects Telegram to the existing Hermes LifeOS profile only. PostgreSQL
capture/query tools, independent Telegram raw-message capture and cron destination
migration remain pending; do not assume new Telegram entries already appear in
the new Dashboard. Existing WhatsApp/cron routing was not changed.

## 2026-11-06：日常助理第一階段（後續實作）

本節更新前面歷史紀錄中的待辦狀態；不是改寫當時的驗證結果。

### 已加入

- Alembic `0003`：`time_entries`、`discussion_summaries`、`summary_sources`。只新增資料表，不刪除或改寫原文。
- 認證 API：`POST/GET /time`、`POST/GET /summaries`、`GET /summary-pending`；完整 JSON 匯出包含新資料表。
- 時間資料分 `planned`／`actual`；活動日期與資料庫輸入時間分開。兩端時間都未知時不計算時長；已知時間需含 offset、符合 IANA 時區並驗證活動開始日。允許跨日及重疊，不直接加總重疊時間。
- 摘要至少連結一筆存在的原始事件；固定 external ID 重試去重，內容衝突回傳 409，不默默替換。
- Streamlit 新增「討論摘要」及「時間紀錄／規劃」分頁。時間可按類型／活動日期篩選，保留來源 ID 供回查。
- `core/lifeos_client.py`：在 API container 內使用現有執行 token 的受限 CLI 橋接，JSON 經 stdin 傳入，不把 token 交給模型。Hermes 原本已有 Docker socket 權限；此橋接不是 Docker 權限沙箱。
- `life-assistant` skill：時間規劃／實際活動、補記日期、摘要、轉錄歧義與工具成功檢查規則。

### 選用 Telegram 背景擷取與本地摘要

`assistant` 是選用 Compose profile：

```powershell
# 預覽，不改設定
python setup_assistant.py --local-stt --auto-summaries
# 私有備份後套用：不發送 Telegram 訊息，不建立提醒
python setup_assistant.py --apply --local-stt --auto-summaries
docker compose -f core/compose.yml --profile assistant up -d --build
docker compose restart hermes
```

安裝工具從根目錄私有 `.env` 取得 Hermes home 與單一正整數 Telegram chat ID，將 worker 所需非 Bot 憑證設定存入私有 `core/.env`。先備份設定、SOUL、技能及 core `.env` 至儲存庫外的 Hermes backups；SOUL 只更新有標記的區段，不取代個人內容。

- 每 60 秒重新核對 `state.db` 中指定私訊、`lifeos` profile 的 Telegram 使用者文字；以來源訊息 ID 去重，不擷取其他聊天或助理回覆。
- 只讀 Hermes 已保存的內容，不直接輪詢 Bot，不會與 Hermes 爭搶 Telegram updates。原始媒體與未持久化訊息不在保護範圍。
- **權限限制**：worker 需要唯讀掛載 Hermes home 以讀 SQLite 與 WAL；這個目錄仍含私人資料，並非只開放單一資料表的沙箱。不要將映像或 worker 視為不受信任程式。
- 擷取與摘要分開執行緒，模型失敗不阻擋擷取。只將摘要送往配置的本地 Ollama，不把日記送到搜尋服務。
- 每 5 分鐘檢查待整理來源；對話最後一筆訊息距今約 30 分鐘才整理。每批最多 10 筆、每則最多取 1,000 字摘要片段，完整文字保留在原始事件。不是每天一次的日記，也不保證涵蓋助理論述。
- 成功保存摘要後，以來源關聯排除已處理事件；重啟會補處理待整理的歷史訊息，無內容不產生摘要。模型呼叫可能耗用 GPU／CPU 並與聊天競爭資源。將 `LIFEOS_AUTO_SUMMARIES=false` 後重建 worker 可停止自動摘要，保留原文擷取。
- 摘要為 AI 整理稿，可能有錯；不自動建立已完成活動、財務交易、承諾或待辦。
- 目前完整掃描適用小型個人歷史；大量資料需改進分頁、增量游標與公平排程。來源文字變更會拒絕覆寫，需人工處理；不會同步來源刪除。

### 語音、搜尋與圖片

本次配置 Hermes `stt.provider=local`、faster-whisper `small`、CPU/int8、中文提示，並啟用轉錄回顯；已查核安裝版原始碼支援這些設定，並成功下載及載入本地 small 模型。明確 local 不會在不可用時默默上傳至雲端。首次轉錄需下載模型；語音辨識結果尤其日期／時間需使用者實測。套件可由 Hermes 延遲安裝；容器重建後可能需重裝／重新下載，尚未製作固定的語音依賴映像或持久模型快取。

網路沿用已存在的 Tavily 設定，公開搜尋測試成功；查詢會送往該外部服務並可能消耗既有額度。不可把私有日記、token 或內部 URL 當搜尋查詢。圖片工具在目前版本使用 FAL 等後端，但尚未配置／驗證可用圖片服務，也未開通付費生成。

### 驗證及尚未完成

新增前已建立 PostgreSQL dump 並在暫存資料庫還原驗證（451 原始事件／15 日記）。隔離測試以受限 `lifeos_app` 角色驗證時間／摘要寫入及重試，另驗證遷移、去重、內容衝突、時間 offset／日期／區間驗證、planned／actual 分離、未知時長、來源關聯、禁止刪除及匯出；擷取測試驗證聊天／profile／角色隔離與唯讀來源。

背景摘要最初使用 27B 模型時遇到 HTTP 錯誤／載入逾時，未將失敗來源標記為已整理。改用本機已存在的 `qwen3:4b`，16K context、停用 thinking，降低背景處理負擔；主要聊天模型未變更。摘要模型可由 `LIFEOS_SUMMARY_MODEL` 覆寫，需先自行安裝該模型。

部署後已驗證：未認證 health 為 401，新 API 讀取與 Dashboard HTTP 為 200，Hermes 經 CLI 可連 Core，worker 已核對並擷取 94 筆既有 Telegram 使用者文字，並已實際保存第一批討論摘要（連結 10 筆來源），Ollama 可連線。摘要數量將隨背景處理增加；原有 15 篇日記未改寫，未向正式資料庫插入虛構時間活動。測試資料只寫入暫存測試資料庫。

API 新增認證 healthcheck，worker 等待 API 健康後才啟動，避免啟動競爭導致首輪處理延遲。摘要寫入以 advisory transaction lock 序列化重試，不授予原文／摘要 UPDATE 權限。

仍待實際語音、Telegram 自然語言時間寫入與瀏覽器操作驗證。時間紀錄修訂、完整日曆與自動時間萃取尚未完成；目前透過技能呼叫 API，不承諾模型每次都會呼叫成功。提醒需先確認使用者時區與每日時刻；尚未建立新提醒，也未變更舊 WhatsApp 排程。

## 2026-11-06：照片附件 MVP（後續實作）

- Alembic `0004` 新增不可改寫的照片原檔／預覽與 append-only 標記歷史；直接存 PostgreSQL，無需額外檔案 volume，pg_dump 同時備份照片。
- 新增認證照片 API、網頁「照片附件」分頁與日記附件預覽，支援使用者確認日期、說明與日記連結；不從 EXIF 猜日期，不自動推論活動已完成。
- 僅接受 JPEG／PNG／WebP，10 MiB／2,500 萬像素內，預覽清除 EXIF／GPS；原檔 bytes 與 SHA-256 保留。原檔仍可能含定位資訊。
- Telegram 照片透過 life-assistant 明確呼叫受限圖片快取橋接，不掃描其他圖片，也不直接輪詢 Bot。**背景文字 worker 並未新增獨立照片擷取**，仍需模型工具操作與實際收發驗證。
- `setup_assistant.py --local-vision` 先查核現有本地 Ollama 模型的 vision 能力，再配置 native image input；沒有啟用雲端輔助辨識或付費圖片生成。
- JSON 匯出新增照片中繼資料與標記歷史，但不含二進位原檔；完整照片備份使用 PostgreSQL dump。backup --verify 新增還原照片原檔 hash 檢查。
- 測試使用合成照片、受限 runtime 角色與暫存資料庫，涵蓋 HTTP 認證、大小／格式限制、原圖保留、預覽隱私、日期／來源／日記驗證、標記版本、衝突與 Streamlit 附件呈現；沒有將虛構照片寫入正式資料庫。

使用方式、路由、備份、Streamlit 媒體暫存限制與驗證範圍見 [照片附件說明](PHOTOS.md)。本節實作照片時，技能樹、目標表、測驗記分與娛樂喜好推薦仍未實作；後續技能／目標進展見下節。

## 2026-11-06：技能樹與目標表 MVP（後續實作）

- Alembic `0005` 新增技能階層、正式目標、目標更新快照、具外鍵的來源關聯與可撤回／恢復的關聯狀態。執行角色只可 SELECT／INSERT，不修改原始事件或舊版本。
- 網頁「技能樹 / 目標表」可建立分類與目標、查詢相關日記／時間／照片／摘要／原文、檢視來源、更新目標並保留歷史。初始不預設使用者能力、期限或虛構目標。
- 父分類包含子分類；相同來源去重，已知 actual 時段取聯集排除重疊。planned 與未知時長分開，不把日記／照片／摘要另外換算成投入時間。
- 新路由 `/skills`、`/goals`、`/goals/{id}/updates`、`/growth/links`、`/growth/links/{id}/state`、`/growth/overview`、`/events/{id}` 均需認證；CLI 與 life-assistant 技能已加入對應資源。
- 所有建立／更新需明確確認與來源。一般聊天與助理建議不自動成為目標；完成狀態不由時數或照片推定。版本衝突回傳 409，關聯調整不刪除證據。
- JSON 匯出與 PostgreSQL dump 包含新表。隔離測試驗證受限角色 HTTP 寫入、認證、來源、重試、階層彙整、重疊、未知時間、目標不自動完成、明確狀態更新、撤回／恢復、來源回查及匯出；UI 測試驗證僅查看／未確認不寫資料。

正式部署確認：schema 為 `0005`，原有 545 筆事件／15 篇日記保留，技能與目標皆為 0，未插入合成資料。新路由未認證為 401、認證後為 200，Hermes 已安裝 life-assistant 0.3.0，實際 CLI 橋接可查詢 skills／goals，網頁 HTTP 200。部署前後皆完成 PostgreSQL dump 與隔離還原驗證；23 項既有／新增單元與 UI 測試，以及隔離資料庫 HTTP 驗證通過。

Telegram 可以直接傳照片並要求保存／關聯，網頁不是唯一入口；照片工具的實際收發仍需使用者測試，未新增獨立媒體封存。技能改名／移動、題庫記分、娛樂推薦與完整自動分類尚未完成。操作與限制見 [成長總覽說明](GROWTH.md)。
