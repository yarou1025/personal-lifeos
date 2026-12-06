# Personal LifeOS：個人生活記錄與知識管理

以 **Telegram、持久化資料庫與本地 Ollama**為新核心，保留既有 **Hermes、WhatsApp 封存、照片與技能／目標**功能。GitHub 專案與本機資料夾均改名為 `personal-lifeos`；既有 Docker 掛載已更新，Docker project／volume 名稱維持不變，避免影響既有資料。

新增可靠文字接收、日記／問答分流、確認流程、有限重試、多筆知識萃取、日期與分類修訂、主題合併、證據回顧、可選語意搜尋、知識關聯及生活實驗。**問答原文暫存 7 天，可另保留一句話關注主題摘要；日記持久保存。**

**本機已正式啟用 Telegram 文字日記入口，schema 為 `0007`；但不是所有 Phase 已完成驗收。** 傳生活片段會出現日記／問答選項，問答也可按【將我的原文新增為日記】。新入口直接呼叫本地 Ollama，同一 Bot 的 Hermes 收訊與舊 `assistant` 擷取已停用；Hermes 工具整合、媒體接收及使用者手機端最後驗收仍有缺口。詳見 [新核心操作與實作狀態](docs/PERSONAL_LIFEOS.md) 的完整功能／限制與 [架構稽核](docs/REBUILD.md)。需求來源為 [設計需求](LifeOS_design_requirements_zh-TW.md)。

新日記在網頁預設的「Personal LifeOS」頁面管理，舊資料不會自動轉成日記，也不套用新問答的 7 天清理政策。下方 Hermes 語音、照片橋接與技能說明屬相容功能，不代表新 Bot 已支援；新入口目前只接收文字，照片可用網頁保存。

**Git 只存放程式碼與通用設定。個人設定、憑證、對話、日記與資料庫不得提交。** 複製此公開儲存庫不會連線到原使用者的帳號或取得私人資料。

## 本地日記網頁

### [開啟 LifeOS 日記網頁 → http://127.0.0.1:8501](http://127.0.0.1:8501)

此連結指向**目前電腦本機**，不是公開網站；需先啟動 `core` 服務。在儲存庫根目錄執行：

```powershell
docker compose -f core/compose.yml up -d --build
docker compose -f core/compose.yml ps
Start-Process http://127.0.0.1:8501
```

- 在網頁側邊欄輸入本機 `core/.env` 的 `LIFEOS_API_TOKEN`。請勿將 token 貼到聊天、截圖或公開紀錄。
- **日記**：搜尋、分頁瀏覽與修改日記；修改需勾選確認，保留舊版本，不改寫原始事件。
- **原始訊息／舊文件**：搜尋已匯入的 WhatsApp 訊息、舊文件與歷史資料，並可依來源篩選。
- **討論摘要**：查看本地模型整理稿、來源事件 ID 與討論時間範圍；摘要不等於已完成事項。
- **時間紀錄／規劃**：分開瀏覽實際活動與計畫，顯示活動日期、輸入時間、時區與已知時長。時間不明不硬算，跨日活動按開始日期歸檔。
- **照片附件**：上傳、預覽與下載收到的原檔；標記活動日期、保留說明歷史，並連結到指定日記。
- **技能樹／目標表**：建立分類與正式目標，連到日記、時間、照片、摘要或原始事件；查看投入、更新目標狀態、回查來源與撤回錯誤分類，不自動打等級或完成百分比。
- **JSON 匯出**：包含私人文字、摘要、時間紀錄與照片中繼資料；**不含照片原檔**，完整備份請使用 PostgreSQL dump。
- 本機 API 位址為 `http://127.0.0.1:8010`，資料路由需 Bearer token。

首次安裝須先依 `core/.env.example` 建立私有 `core/.env`、設定三組獨立密鑰與來源路徑。已有資料庫時，不可只修改 `.env` 就當作完成密碼輪替。完整設定、匯入及備份流程見 [遷移與操作說明](docs/MIGRATION.md)。

> 舊部署可選用 `assistant` 服務，每分鐘擷取指定 Telegram 私訊中 Hermes 已保存的使用者文字；本機切換後已停止此服務，請勿與新入口同時啟用。對話安靜約 30 分鐘後，背景以本地模型分批整理摘要。這不是逐句即時日記，也不保證涵蓋媒體或未收到的訊息。已提供輕量技能／目標頁面；完整 Today、習慣、回顧與設定仍未實作。服務僅綁定本機，請勿直接公開到網際網路。

## 照片與本地看圖

「照片附件」分頁支援 JPEG／PNG／WebP，單張上限 10 MiB／2,500 萬像素。原檔與預覽存在本機 PostgreSQL，不進 Git；預覽移除 EXIF／GPS，中繼資料仍保留在原檔，轉傳前請注意。照片活動日期可保持未知，不靠 EXIF 或上傳時間猜測。

**Telegram 可以直接傳照片，不必改用網頁上傳。** 在 Bot 對話點迴紋針／相簿，附上保存要求；需要保留畫質可選「以檔案傳送」。

Telegram 的 `life-assistant` 已加入特定照片保存橋接；目前仍依賴助理呼叫工具，**不是獨立、不漏接的媒體封存**。本地主要模型已宣告 vision 能力，可經 `setup_assistant.py --local-vision` 查核並配置 native image input；實際傳圖、辨識品質與看圖出題需驗證。照片保存不等於已辨識，也不會自動算成已完成活動。

使用方法、限制、API 與照片備份見 [照片附件說明](docs/PHOTOS.md)。

## 技能樹與目標表

網頁「技能樹 / 目標表」提供階層分類、正式目標、關聯來源與成長總覽。也可在 Telegram 要求助理建立、查詢或整理已保存資料；一般聊天與模糊想法不自動變成正式目標。

- 父分類包含子分類；同一來源去重，實際已知時段取聯集排除重疊，規劃與未知時長分開。
- 日記、照片與摘要只作相關證據，不因有投入就自動完成目標或宣告精通。
- 目標更新保留歷史；關聯可撤回／恢復，不刪除原始紀錄。
- 第一版不提供技能改名／移動、測驗記分、經驗值或娛樂推薦，亦未自動分類所有舊資料。

網頁與 Telegram 操作、限制及 API 見 [成長總覽說明](docs/GROWTH.md)。

## 目前系統架構

系統分為兩個獨立的 Docker Compose 專案：原有對話／封存服務，以及新的日記資料核心。

```text
原有服務：docker-compose.yml

WhatsApp ────────────────> Hermes Gateway <──> Ollama 本地模型
                            │                 qwen3.5-27b-lifeos
（此 Bot 的 Hermes Telegram 已停用）
                            ├─> 私有 Hermes 對話紀錄（state.db）
                            │       │ 唯讀讀取 WhatsApp 使用者訊息
                            │       v
                            │   獨立封存服務 lifeos-archive（禁用網路）
                            │       └─> SQLite 原文封存 + Markdown 匯出
                            │
                            └─> LifeOS 工具／技能
                                    └─> SQLite 日記原文、每日狀態、待確認筆記
                                        + Markdown 日記

新資料核心：core/compose.yml（lifeos-core）

既有封存／SQLite 日記／舊文件
    │ 明確執行匯入，保留來源；舊來源非持續同步
    v
PostgreSQL 17 <──> FastAPI（Bearer token）<──> Streamlit 日記網頁
    │              127.0.0.1:8010             127.0.0.1:8501
    ├─ 原始事件、日記、照片、技能／目標與關聯歷史
    └─ pg_dump 備份 + 暫存資料庫還原驗證

Telegram Bot → 獨立 telegram 服務 → PostgreSQL 原文／模式／確認按鈕
                                 → knowledge worker → 本地 Ollama
                                    ├─ 日記萃取（授權後才建立）
                                    ├─ 短期問答＋另存日記按鈕
                                    └─ 獨立關注摘要與證據回顧

舊 assistant worker 已停止；Hermes 工具／照片橋接保留程式碼，但未接入新 Bot。
```

### 元件與整合狀態

| 元件 | 目前功能與邊界 |
| --- | --- |
| Hermes + Ollama | 本地模型對話與 LifeOS 技能；沿用私有 Hermes home 與既有模型 volume |
| WhatsApp 獨立封存 | 從 Hermes 已保存的訊息唯讀擷取原文，另存 SQLite 與 Markdown；不是直接攔截所有入站訊息 |
| `lifeos_state.py` | 保存日記原文、每日狀態、待確認筆記與筆記全文搜尋；筆記整理與原文保存分開 |
| PostgreSQL + Alembic | 新資料核心、結構遷移、原始來源保留；資料庫未對外開放連接埠 |
| FastAPI | 認證後管理日記、來源、修訂與匯出；新 capture 資料可明確刪除，舊 raw_events 仍無 runtime 刪除權限 |
| Streamlit | 本地日記與歷史資料瀏覽、搜尋、修改及匯出 |
| Telegram | 本機已切換獨立入口：持久模式、日記／問答確認、問答另存日記、查看與撤銷；手機端最後驗收待使用者完成 |
| knowledge worker／舊 assistant | 新知識 worker 已執行；舊 Hermes 擷取已停用，避免把問答永久複製到舊表 |
| 語音 | 支援配置本地 faster-whisper 轉錄，明確選用 local，不自動轉送雲端；首次需下載模型，實際辨識需語音測試 |
| 照片／看圖 | 本機照片保存、預覽、日期標記與日記連結；Telegram 工具操作與本地 native vision 需實際傳圖驗證 |
| 網路／圖片生成 | 沿用已配置的搜尋後端；圖片生成仍需另配後端與費用確認 |
| 技能／目標 | 自訂階層、正式目標、來源關聯、投入總覽、狀態歷史與關聯撤回；Telegram 自然語言操作待實測 |
| 尚待完成 | 自動時間萃取的端到端驗證、時間修訂、完整日曆、測驗記分／推薦、技能改名／移動、提醒時區／時刻確認、獨立媒體擷取與排程路由遷移 |

**一般 Telegram 文字與討論摘要，不會自動被判定為日記或已完成活動。** 原有 WhatsApp 與排程路由未因新核心而切換。詳細狀態見 [遷移紀錄](docs/MIGRATION.md)；原有封存資料流與限制見 [架構與整合邊界](docs/ARCHITECTURE.md)。

## 專案目錄

| 路徑 | 用途 | 是否公開 |
| --- | --- | --- |
| `docker-compose.yml` | Ollama、Hermes gateway、禁用網路的封存服務 | 是 |
| `archive_whatsapp.py` | 獨立 SQLite 訊息封存與原子 Markdown 匯出 | 是 |
| `lifeos_state.py` | 日記原文、每日狀態、待確認筆記、筆記／全文搜尋 | 是 |
| `core/` | PostgreSQL、Alembic、FastAPI、Streamlit、舊資料匯入與備份工具 | 程式公開；`.env` 不公開 |
| `setup_telegram.py` | 從本機私有設定配置舊 Telegram gateway | 是；憑證不公開 |
| `setup_personal.py` | 新 Bot 切換的設定預覽、私有備份、套用及回復；不輸出憑證 | 是；預設不套用 |
| `setup_assistant.py` | 預覽／備份後套用助理技能、本地轉錄與背景擷取設定 | 是；預設不套用 |
| `profile/` | 通用指令、設定與排程範本 | 是 |
| `models/` | 模型定義，不含模型權重 | 是 |
| `manage.py` | 擷取私人設定、備份與明確套用已審閱設定 | 是 |
| `docs/` | 架構、操作、遷移與隱私文件 | 是 |
| `.env` | 本機 Docker 路徑、聊天識別碼、既有專案／volume 名稱等 | **否：已忽略** |
| `local/` | 實際 gateway／profile 設定、個人 SOUL、排程快照 | **否：已忽略** |
| 儲存庫外的 Hermes home | 實際憑證、工作階段、日記、資料庫與排程狀態 | **否：不在儲存庫內** |

## 日記與原始訊息如何保存

請區分三種紀錄，不要把模型的對話摘要視為日記已成功落盤的證明：

1. **Hermes 對話紀錄**：來源對話，包含助理回覆。
2. **獨立原文封存**：指定 WhatsApp 對話中已保存的使用者文字，包含一般聊天，不限日記。
3. **日記／筆記**：由明確工具寫入；先保存完整原文，再提供可選的筆記整理，需經使用者確認才提交筆記。

新核心匯入時保留來源，原始事件與可編輯日記分開存放。舊文件不會自動拆成每日活動，也不會自動被判定為已完成任務或財務交易。

原有文字封存**無法補回 Hermes 未收到或未保存的訊息，也不包含媒體二進位檔**。照片需另外成功寫入新核心才會包含在其 PostgreSQL 備份內。同一磁碟上的副本不是異地備份，仍需加密、獨立儲存及還原驗證。

## 日常操作

以下指令均在儲存庫根目錄執行。原有服務需要先完成私有 `.env` 設定：

```powershell
# 原有對話／封存服務
docker compose ps
docker compose logs --tail 30 lifeos-archive
docker compose restart hermes

# 新日記核心：與原有服務分開管理
docker compose -f core/compose.yml ps
docker compose -f core/compose.yml logs --tail 30 api dashboard

# 選用背景擷取／摘要：先依遷移文件完成設定
docker compose -f core/compose.yml --profile assistant up -d

# 僅停止新核心，不影響原有 WhatsApp 服務
docker compose -f core/compose.yml stop
```

**不要對任一專案執行 `down -v`，也不要另外啟動舊位置的 Compose 堆疊或刪除既有模型 volume。** 請勿公開未遮蔽的日誌或 `docker compose config` 展開結果。

設定套用、備份、回復及權限限制見 [原有部署操作說明](docs/OPERATIONS.md)；新核心匯入、PostgreSQL 備份與還原驗證見 [遷移操作說明](docs/MIGRATION.md)。

## 本地模型

背景摘要預設使用已安裝的較小模型 `qwen3:4b`（可由 `LIFEOS_SUMMARY_MODEL` 調整），與主要聊天模型分開。部署時 27B 背景摘要曾載入逾時，因此不沿用它處理背景工作。

預設 gateway 與 WhatsApp LifeOS profile 使用 `qwen3.5-27b-lifeos`，定義於 `models/Modelfile.lifeos`。Compose 將此檔唯讀掛載至 Ollama 的 `/Modelfile`；修改後需明確重建：

```powershell
docker compose exec ollama ollama create qwen3.5-27b-lifeos -f /Modelfile
docker compose restart hermes
```

舊模型標籤可能仍保留在私有 Ollama volume 供回復使用；刪除儲存庫中的舊 Modelfile 不會刪除模型權重。

## 測試與隔離示範

原有工具需要 Python 3.10+、SQLite FTS5 與時區資料；Windows 可能需要 `python -m pip install tzdata`。

```powershell
python -m unittest -v test_archive test_state test_manage
python -m unittest discover -s core -p test_migrate.py -v
docker compose -f core/compose.yml run --rm schema python -m unittest -v test_assistant

# 新核心整合測試：建立並刪除獨立的暫存測試資料庫
docker compose -f core/compose.yml run --rm --build schema python test_database.py
```

原有單元測試使用合成的暫存資料庫，不會開啟實際聊天紀錄。本地日記 CLI 示範請使用全新的私人輸出目錄，明確設定 `LIFEOS_ROOT`：

```powershell
$env:LIFEOS_ROOT = Join-Path $env:TEMP ("lifeos-demo-" + [guid]::NewGuid())
python ./lifeos_state.py init
python ./lifeos_state.py append-journal "虛構範例：今天完成了一項小任務。"
```

Docker 仍保留已安裝 profile 的 CLI 掛載路徑，讓既有技能與排程持續運作。

## 新環境安裝注意事項

這是個人部署專案，**不是一鍵完成 WhatsApp 配對的安裝工具**。原有 Compose 配置需要 Docker Desktop／WSL2、支援的 NVIDIA GPU、已私下初始化並配對的 Hermes、適當模型標籤與既有 Ollama volume。

- 原有服務：複製 `.env.example` 為 `.env`，填入自己的私人設定，並在本機調整通用 profile 範本。
- 新日記核心：另依 `core/.env.example` 配置 `core/.env`，參閱遷移文件啟動與匯入資料；不會自動連上原有 Hermes。
- Telegram：`setup_telegram.py` 使用儲存庫根目錄的私有 `.env`；`core/.env` 不放 Telegram 憑證。設定步驟與目前驗證範圍見遷移文件。
- 不要使用原使用者的憑證，也不要上傳實際 Hermes home。

`profile/lifeos-proposal.yaml` 是早期設計提案，不代表已實作 Google 權限、批次處理、備份排程或審批執行器。

## 隱私與安全

`.gitignore` 不是加密，也不會移除已追蹤的資料或 Git 歷史。每次公開推送前，請審閱暫存變更並使用機密掃描工具。Hermes 現有掛載包含專案目錄及 Docker socket，權限範圍較廣，並非完整沙箱；詳見操作文件。

- [隱私檢查清單](docs/PRIVACY.md)
- [初始清理審查](docs/CLEANUP_REVIEW.md)
- [架構與可靠性限制](docs/ARCHITECTURE.md)
- [新核心遷移、驗證與待辦事項](docs/MIGRATION.md)

本專案未替抽出的程式碼宣告新的授權條款。不包含實際日記或財務紀錄；`examples/journal.md` 為虛構範例。
