# Personal LifeOS：新核心操作與實作狀態

## 保存政策：不是「日記只保存 7 天」

- 明確授權的日記原文：長期保存，先入庫，再呼叫本地模型。
- 問答、搜尋及取消內容：伺服器原文暫存 7 天；清理時也移除工作中的回答、來源片段等衍生暫存。
- 關注主題：問答可另外產生一句話 AI 摘要，例如「這段時間曾詢問論文寫作與專注方法。」獨立於日記，不當成生活事實、診斷或問題已解決的證明。
- 關注摘要長期保存，但仍可能包含敏感資訊，請在網頁檢查。原文到期後標示 `source_purged`，不宣稱能回查逐字證據。
- 清理由 `knowledge` worker 執行；服務停止期間不會準時清理，恢復後補做。不會清理舊 `raw_events` 或 Hermes 自己保存的聊天紀錄。
- 刪除新訊息會真正刪除線上來源及其知識、索引、摘要、修訂和受影響回顧；為避免留下衍生私人文字，也清除同一擁有者的生活實驗與暫存回顧工作。此為保守策略，非精細的逐欄位遺忘。
- 刪除後只保留不含文字的來源 UUID 墓碑，防止同一訊息重送而復活；不保留原文、回答或萃取內容。
- 既有備份、Telegram 平台副本、Hermes 舊歷史不會被這個刪除 API 遠端抹除。若需刪除那些副本，須另依各系統政策處理。還原舊備份後須重套刪除要求，再開放服務。

## 架構與相容性

```text
Telegram 獨立接收（選用，尚需正式切換驗證）
  → PostgreSQL 原文／模式／確認狀態
  → 持久工作佇列（交易寫入、來源去重、租約、最多 5 次）
  → 本地 Ollama
      ├─ 多筆萃取 → 知識紀錄＋逐字來源
      ├─ 問答／搜尋 → 短期結果，不建立日記
      └─ 一句話關注主題 → 獨立摘要

程式／SQL 決定日期期間 → 每日／週／月回顧 → 逐筆證據、版本、過期狀態
Streamlit → 原文／萃取檢查／分類日期修正／主題合併／關聯／生活實驗／工作／匯出刪除
```

保留舊 Hermes、WhatsApp、照片與技能／目標功能。**新核心問答目前直接使用 Ollama，尚未把 Hermes 的工具助理接入新 Bot。** 不會為了整合而把 Docker socket 或 owner 資料庫權限交給模型，也未引入 Pi 或多 Agent。

新資料位於 `capture_*`、`knowledge_*` 等獨立表；舊資料透過舊頁面存取，不會無審核地轉成新知識或日記。保留 Compose 名稱 `lifeos-core` 與舊 project／volume 名稱。本機資料夾已改名為 `personal-lifeos`，原有 Ollama／Hermes／封存服務的 bind mount 已重新建立；此改名不會套用新資料庫遷移或切換 Telegram 接收入口。

## 新 API（均需原有 Bearer token）

新路徑以 `/life` 開頭，且核對 `LIFEOS_TELEGRAM_CHAT_ID`：預設拒絕、僅允許同一使用者的私訊。

| 路徑 | 功能 |
|---|---|
| `GET/PUT /settings` | 持久模式及 IANA 時區 |
| `POST /capture` | 來源去重與原文先寫；不等待模型 |
| `POST /confirm/{id}` | 操作者／聊天室／狀態／期限驗證與冪等確認 |
| `GET /messages` | 原文與處理狀態 |
| `DELETE /messages/{id}` | 明確確認後刪除線上原文及衍生資料 |
| `GET /records` | 文字、主題、事件日期／記錄日期查詢，日期終點不含 |
| `PATCH /records/{id}` | 日期／分類修訂、樂觀鎖、回顧過期標記 |
| `GET /concerns` | 獨立關注主題摘要與原文到期狀態 |
| `GET /jobs`、`POST /jobs/{id}/retry` | 工作結果／有限重試與失敗清單 |
| `GET/POST /reviews` | 有證據的日／週／月／季回顧及版本 |
| `GET/POST /review-jobs` | 持久回顧排程；Telegram 回顧不阻塞收訊 |
| `GET /topics`、`POST /topics/merge` | 主題分布與合併，保留修訂歷史 |
| `GET /hybrid-search` | 關鍵字／可選語意／關聯篩選 |
| `GET/POST /entities`、`POST/DELETE /relationships` | 專案／人物／書籍／目標／主題與紀錄關聯 |
| `GET/POST /experiments`、`PATCH /experiments/{id}` | 使用者選擇的實驗、假設與結果 |
| `GET /export` | 新核心一致性 JSON 快照（包含修訂與證據） |

所有新 API 的 `user_id` 與 `chat_id` 均須符合允許 ID；持有單一 API token 即具有此個人部署的管理權，不是多租戶身份驗證。

## 啟動與測試

先備份並還原驗證，再跑隔離測試：

```powershell
python core/backup.py --directory "$env:USERPROFILE\.hermes\backups\personal-lifeos" --verify
docker compose -f core/compose.yml build schema
docker compose -f core/compose.yml run --rm --no-deps schema python -m unittest discover -p 'test_*.py' -v
docker compose -f core/compose.yml run --rm --no-deps schema python test_database.py
```

資料庫測試只建立／刪除隨機命名的暫存資料庫，不向正式資料庫加入虛構日記。正式遷移是 Alembic `0006`，禁止破壞性 downgrade。

啟用 API／網頁／背景工作，但不啟動新 Telegram polling：

```powershell
docker compose -f core/compose.yml --profile personal up -d --build api dashboard knowledge
```

網頁仍為 <http://127.0.0.1:8501>，輸入 API token 後選「Personal LifeOS」，再輸入允許的 Telegram 私訊 ID。既有日記、照片與技能／目標頁面維持可用。

`LIFEOS_PROCESS_MODEL` 預設 `qwen3:4b`，負責結構化整理；`LIFEOS_CHAT_MODEL` 可獨立配置，Compose 預設沿用 `qwen3.5-27b-lifeos` 問答。不下載模型，不啟用外部 API。`LIFEOS_OLLAMA_URL` 限制為本機／Compose Ollama 位址，不跟隨 HTTP redirect。生成的中文欄位使用 OpenCC `s2twp` 正規化，程式碼、網址、引文與原始來源不轉換。

## Telegram 切換閘門

**不可讓 Hermes 與新服務同時 polling 同一個 Bot。新 `telegram` profile 預設關閉。**

1. 保留私有設定與 PostgreSQL 備份。
2. 在私有 Hermes `lifeos` profile 停用此 Telegram platform，重啟後確認停止 polling；不要停掉 WhatsApp 或刪除 volume。
3. 將現有 Bot token 私下配置至 `core/.env` 的 `TELEGRAM_BOT_TOKEN`，核對 `LIFEOS_TELEGRAM_CHAT_ID`；不得貼到日誌或 Git。
4. 停用舊 `assistant` 背景擷取，避免一般問答又被永久複製至舊資料表。
5. `docker compose -f core/compose.yml --profile personal --profile telegram up -d --build knowledge telegram`。
6. 由使用者實測 `/mode`、`/ask`、`/log`、混合確認、重複點擊、取消、模型停止及重啟。
7. 若失敗，先 stop 新 `telegram`，再恢復 Hermes Telegram 設定。不要使用 `drop_pending_updates` 或 `down -v`。

新 Bot 保存 polling offset，DB 寫入具有來源冪等性。回覆傳送與 Telegram 無法做同一筆資料庫交易；若傳送成功後程序崩潰，可能重複回覆，但不會重複新增同一則日記。原始 Telegram 訊息若被刪除導致 reply 失敗，需在工作／服務檢查中處理，不承諾不漏送通知。平台本身也不永久保留未消費 updates，不能承諾無限期離線不漏收。

## 排程、時間與檢索限制

- 常見「今天／昨天／前天」與 ISO 日期以平台 timestamp 及當時時區解析；多個不同日期或未知表達保留未知，待人工確認，不捏造午夜。尚無完整複雜自然日期解析器。
- 每日／週／月排程取各使用者時區上一個已結束期間；SQL 唯一鍵防重。啟動只補最近完整期間，不無限回補全部歷史。無事件日期證據時不產生虛構回顧。
- 回顧只使用原始片段，500 筆來源上限；超限回報而非靜默截斷。更正來源會使已存回顧過期。
- 中文關鍵字支援子字串與 PostgreSQL `simple` 全文比對，不宣稱已有中文斷詞。
- 設定已在 Ollama 安裝的 `LIFEOS_EMBED_MODEL` 後，worker 建立語意索引。未設定顯示 `disabled`，模型不可用顯示 `unavailable`；不偷偷下載或轉雲端。小型個人資料以 JSON 向量／cosine 搜尋，候選上限 5,000 並明示截斷；大量資料再遷移 pgvector。
- 回答列出檢索來源，但生成模型仍可能誤解／捏造；來源清單不是逐句證實。請在重要決策前回查原文。

## 尚未完成的需求（不可宣稱全 Phase 驗收完成）

- 新 Telegram 入口的獨立圖片／語音原檔接收、語音轉錄、連結擷取與原生看圖；目前不接受媒體時會明確提示未保存，不假稱成功。原照片網頁與舊 Hermes 功能仍可用。
- Hermes 工具助理與新入口的安全整合、實際 Bot 切換與實機驗收。
- 已完成萃取的安全重新處理／候選比較；目前只有失敗工作重試，不覆寫人工修訂。
- Telegram 寫入後的完整【查看／修改日期／修改分類】快捷按鈕；目前在網頁操作，Bot 提供 `/undo`。
- 獨立可編輯領域字典、主題別名、完整 tasks 與既有目標的新知識來源連結、生活實驗結果修訂歷史。
- 確認過期的全面併發／故障注入驗收、語意模型實機品質測試、所有新路由 HTTP 端到端測試、備份到期自動清除與刪除要求重套工具。

範圍涵蓋 Phase 0–3 的核心功能，但以上缺口未補齊以前，不應把本次改寫稱為「全部完成」。Google Calendar 為選配，未新增授權或連線。
