# 照片附件：保存、日記連結與本地看圖

## 目前提供的功能

- 日記網頁新增「照片附件」：上傳、預覽、下載收到的原檔、搜尋使用者說明。
- 活動日期、來源訊息時間、入庫時間分開；不從 EXIF 或上傳時間猜活動日期。
- 使用者確認後可連到指定日記；修改日期、說明或連結保留舊標記，不改原檔。
- 支援 JPEG、PNG、WebP，單張最多 **10 MiB／2,500 萬像素**；拒絕動圖、SVG、HEIC、其他文件及偽裝圖片。
- 原檔與清除中繼資料的 JPEG 預覽都存在本機 PostgreSQL，受持久 volume 保護，不在 Git。

這是個人使用的輕量附件功能，不是完整相簿、OCR 資料庫、技能樹或測驗系統。

## 網頁使用方式

開啟 <http://127.0.0.1:8501>，輸入本機 API token，選擇「照片附件」。

1. 選擇照片並填寫自己的說明；可留空，不會自動捏造圖說。
2. 若知道活動日期，勾選日期確認並指定日期；否則保持未知。
3. 勾選保存確認，再按「保存照片」。
4. 在下方照片清單編輯說明、活動日期或日記連結；連結日記時明確採用該日記日期。
5. 在日記分頁展開文章、勾選「顯示這篇日記的照片附件」，可查看已連結圖片。

每頁 20 張照片；日記連結選單提供最近 1,000 筆日記，單篇日記內最多列出 100 張。尚無照片刪除、批次相簿、排序拖曳或拍攝位置介面。

上傳來源、原圖與標記分三次 API 寫入。若中途失敗，可能已保存部分資料，先查看清單再重試；相同操作 ID／內容重試去重，不會默默覆寫原文。重新選擇檔案會開始一筆新的上傳操作。

## Telegram 保存與看圖

`life-assistant` 技能新增照片保存規則。Hermes 收到附件後，可從實際的 inbound image cache 將特定照片交給 `core/photo_bridge.py`；橋接透過 Docker stdin 送入 API container，不將 token 放在命令或 URL。

- 橋接只接受允許的圖片快取根目錄內檔案，拒絕越界路徑與指向外部檔案的 symlink。
- 不掃描所有快取照片，也不從聊天文字中的任意路徑讀檔。只能使用實際收到的附件路徑。
- 相同來源事件與相同照片 bytes 重試去重；同一來源內重複的相同圖片會合併。再次發送的不同訊息可保留不同來源。
- 保存的是 Telegram 交付的 bytes。一般「照片」可能已壓縮；需要傳輸原畫質請用「以檔案傳送」，格式仍須受支援。
- 原文背景 worker **仍只擷取文字，不獨立封存照片**。Telegram 圖片保存目前依賴模型正確呼叫技能，不能當作不漏接媒體的備份。需要實際傳圖驗證，工具未回傳成功不得說已保存。

確認本機模型能力後可執行：

```powershell
# 預覽；查核既有本地 Ollama 模型是否宣告 vision 能力，不上傳照片
python setup_assistant.py --local-stt --auto-summaries --local-vision
# 備份私有設定後套用 native image input 與更新技能
python setup_assistant.py --apply --local-stt --auto-summaries --local-vision
docker compose restart hermes
```

目前 `qwen3.5-27b-lifeos` 宣告 vision 能力，使用現有本地 Ollama 的 native image input；不設定雲端輔助辨識。這只是能力與路由確認，不是實際辨識品質驗證。該 27B 模型曾有載入逾時，照片推論也可能耗時或失敗。失敗時不應自動換未確認的雲端工具。

可以在對話中要求「解釋照片裡的法文」「依這頁出三題」。照片也可透過已加入的 [技能／目標關聯](GROWTH.md) 整理，但不會因為看懂圖片就自動完成歸檔；題庫與成績追蹤仍未實作。

## 隱私與備份

- 預覽會旋轉到正確方向並清除 EXIF／GPS、ICC 與文字中繼資料；**畫面本身仍可能包含人臉、地址或其他敏感內容**。
- 原檔 bytes 不改寫，所以仍可能含定位資訊。下載、轉傳原檔前請自行檢查。
- 圖片 API 的清單、預覽、原檔及標記皆需 Bearer token，預覽／原檔回應使用 `Cache-Control: no-store`，沒有公開靜態圖片目錄。
- Streamlit 顯示與下載會使用框架的本機媒體暫存；它不是多使用者身分隔離方案。不要公開 Dashboard 或媒體網址，仍僅綁定 localhost。
- 私有原圖不進 Git，但 Docker volume、pg_dump 與同機磁碟不是加密或異地備份。
- **JSON 匯出只包含照片中繼資料與標記歷史，不含原圖／預覽二進位**。單張可從 UI 下載原檔；完整照片備份使用 PostgreSQL dump。
- `core/backup.py --verify` 在暫存資料庫還原後，若有照片表，會核對每張原圖 SHA-256；不取代正式資料庫。

## API

所有路由沿用 Core 的 Bearer token 認證。

- `POST /photos?source_event_id=<UUID>&external_id=<stable-id>`：HTTP body 為原始圖片 bytes；實際串流大小受限，不信任副檔名或 MIME 宣告。
- `GET /photos?source_event_id=...&journal_id=...&q=...&limit=20&offset=0`：只有中繼資料與最新標記，不含二進位。
- `GET /photos/{id}/preview`：清除中繼資料的 JPEG 預覽。
- `GET /photos/{id}/original`：以下載附件提供收到的原檔。
- `POST /photos/{id}/annotations`：`external_id`、`caption`、`activity_date`、`journal_id`、`expected_annotation_id`、`confirm:true`。日記連結需日期一致；更新衝突回傳 409，歷史保留。

資料表為 Alembic `0004` 的 `photos` 與 `photo_annotations`。執行帳號只可 SELECT／INSERT，不能 UPDATE／DELETE 原圖或標記歷史。

## 測試

```powershell
docker compose -f core/compose.yml run --rm --build schema python -m unittest -v test_photos test_photo_dashboard
docker compose -f core/compose.yml run --rm schema python test_database.py
```

測試使用合成圖片與暫存資料庫：涵蓋未認證拒絕、串流大小限制、壞格式／動畫拒絕、原圖 bytes／hash、預覽中繼資料移除、來源／日期／日記驗證、版本衝突、受限角色權限、匯出與網頁附件呈現。不得把測試圖片插入正式日記資料庫。
