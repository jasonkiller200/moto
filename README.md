# 頂級黑手智慧車庫管理系統（家庭多車保養紀錄 ＆ 常用原廠零件庫）

這是一個給家庭使用的「多車保養紀錄與原廠零件管理」Web App，採用 **Flask MVC + 原生 HTML5 / CSS3 / 模組化 ES6 JavaScript** 架構。在桌機上以區域網路（LAN）啟動 Flask Server（預設 port `8599`），家中成員用手機或電腦瀏覽器連進 `http://<電腦區網IP>:8599` 就能即時新增、查詢與管理每一輛車的保養履歷、多張發票／施工憑證照片與常用原廠零件庫。

完全零外部 CDN 依賴，所有樣式與圖示皆內建於本機，資料全部落在家裡這台電腦的 SQLite 資料庫與本機資料夾，離線區網也能流暢使用。

---

## 功能列表

- **新增／編輯／刪除保養紀錄**：
  - 輸入日期、當前里程數（預設自動帶入該車最近一次保養里程）、保養項目、油品／零件規格、花費金額與備註。
  - **從常用原廠零件庫一鍵帶入**：表單內可直接點選該車已建檔的常用原廠零件，自動帶入「零件名稱＋原廠料號＋規格」並累加參考單價。
- **單次保養多張照片上傳與管理**：
  - 支援單次或分批選取多張照片（發票、換油里程照、舊品照），上傳前可預覽縮圖或單張取消。
  - 編輯保養紀錄時，可個別移除既有照片或繼續追加新照片，被移除或刪除紀錄的照片會自動從 `maintenance_media/` 清理。
  - 內建**全螢幕多圖檢視燈箱（Lightbox Gallery）**，支援左右切換、鍵盤方向鍵操作與原圖檢視。
- **該車輛常用原廠零件庫（含零件圖片）**：
  - 每輛車擁有獨立的「🔩 常用原廠零件庫」分頁，可紀錄：零件名稱、原廠料號（支援一鍵複製）、對應保養類別、規格補充、參考單價、備註與**多張零件照片**（如外盒料號貼紙、零件正反面）。
  - 支援依保養類別篩選、關鍵字搜尋，以及「➕ 帶入保養表單」快速連動。
- **車輛管理（🚗 車輛管理彈窗）**：
  - 新增車輛（機車／汽車，可設定車牌、引擎號碼、出廠年月、發照日期、初登記日、排氣量 cc 與齒輪油選項）。
  - 修改設定（車輛名稱、保養項目與公里／天數提醒間距的整合清單、預設油品規格、定期車檢／排氣檢驗紀錄與齒輪油設定）。
  - 獨立維護「目前里程」（新增／編輯較高里程的保養紀錄也會自動同步），搭配台灣《道路交通安全規則》第 44 條計算定期車檢／≤250cc 排氣檢驗到期提醒。
  - 刪除車輛（連同該車所有保養紀錄、零件庫、AI 對話與對應照片檔案一併清除）。
- **常用原廠零件庫與庫存提醒**：
  - 支援零件庫存數量（`stock_qty`）、補貨門檻（`reorder_point`）與低庫存警示，以及卡片上 `±1` 快速調整。
- **CSV 匯出與可列印履歷單**：
  - 支援一鍵匯出保養履歷 CSV（UTF-8 BOM、防 Excel 公式注入）與開啟 `print_record.html` 列印履歷單。
- **每車統計 KPI 與篩選搜尋**：
  - 即時顯示每輛車的「累計保養次數」、「累計保養花費」、「最近保養里程」與「常用原廠零件數」。
  - 支援依保養項目分類篩選與關鍵字即時搜尋（自動計算篩選後花費小計）。
- **AI 維修助手（🤖 右側抽屜式面板）**：
  - 支援雙引擎模式（Google Antigravity Python SDK 模式 / 本機 `agy.exe` CLI OAuth 模式），全域設定存於 SQLite `settings` 表。
  - 支援多組對話串（每車獨立）、上傳圖片與文件附件（`.pdf` / `.txt` / `.csv` / `.json` / `.md` 等）、工具呼叫（查詢車庫履歷／零件庫）與 Markdown 回覆渲染；對話紀錄落 SQLite（`ai_sessions` / `ai_messages` / `ai_jobs`），重啟不丟失。
- **PWA 離線優先（手機可安裝為獨立 App）**：
  - Service Worker 快取 App Shell，主機關機時手機仍可查看既有履歷與零件庫。
  - 離線時可**新增與編輯**保養紀錄（含壓縮照片）、**新增與編輯**零件、調整庫存 `±1` 與更新目前里程，先存入手機 IndexedDB 待傳佇列（`outbox`），即時疊加顯示並重算到期提醒；重連主機後自動同步，上傳前可取消或放棄修改。
  - 新增紀錄／零件與庫存增減採 `client_uuid` 冪等去重（重發不會重複寫入），詳情見下方「PWA 與離線同步」。
- **一鍵備份與還原**：
  - 頂欄「一鍵備份」按鈕：以 SQLite online backup 複製資料庫（自動剔除明文 `gemini_api_key`）＋打包全部照片為時間戳 zip，保留最近 10 份（`backups/`）。
  - 還原：以備份包內的 `garage_maintenance.db` 與 `maintenance_media/` 覆蓋專案根目錄同名檔案後重啟服務即可。

---

## 執行方式（含開機自動啟動背景服務）

需求：Windows / macOS / Linux、Python 3.11+、Flask 3.0+。

### 方式一：Windows 開機自動啟動背景服務（推薦，無視窗常駐）
專案內建 PowerShell 服務管理工具 `service.ps1`，透過 `.venv\Scripts\pythonw.exe` 在背景無視窗執行，並自動將日誌寫入 `server.log`。`install` 註冊的開機自動啟動內含 **watchdog**（每 15 秒檢查，服務當掉自動重啟）：

```powershell
cd <專案目錄>

# 註冊 Windows 登入自動啟動，並立即在背景啟動服務
powershell -ExecutionPolicy Bypass -File .\service.ps1 install

# 查看目前服務執行狀態、PID 與最新日誌
powershell -ExecutionPolicy Bypass -File .\service.ps1 status

# 重新啟動 / 停止背景服務
powershell -ExecutionPolicy Bypass -File .\service.ps1 restart
powershell -ExecutionPolicy Bypass -File .\service.ps1 stop

# 取消開機自動啟動並停止服務
powershell -ExecutionPolicy Bypass -File .\service.ps1 uninstall
```

### 方式二：手動前景啟動（開發除錯用）
```powershell
cd <專案目錄>

# 1. 安裝依賴（使用 uv 或 pip）
uv pip install -r requirements.txt

# 2. 啟動伺服器（預設綁定 0.0.0.0:8599）
.venv\Scripts\python.exe run.py
```

- 桌機瀏覽器開：`http://localhost:8599`
- 手機（同一個 Wi-Fi／LAN）開：`http://<電腦區網IP>:8599`

---

## 資料存放與備份

| 位置 | 內容 |
|------|------|
| `garage_maintenance.db` | SQLite 資料庫，含 `vehicles`（車輛主檔）、`records`（保養紀錄，支援多張照片 JSON 清單）、`parts`（原廠零件庫）、`ai_sessions` / `ai_messages`（AI 對話）、`sync_mutations`（PWA 離線同步冪等去重）等表 |
| `maintenance_media/` | 上傳的保養憑證、原廠零件與 AI 對話附件照片（檔名自動消毒與防撞名去重） |
| `backups/` | 一鍵備份產生的 zip（自動保留最近 10 份） |

備份時只需複製 `garage_maintenance.db` 與 `maintenance_media/` 即可（或使用頂欄「備份」按鈕產出 zip）。還原時以備份包內的同名檔案覆蓋專案根目錄後重啟服務。啟動時 `init_db()` 會自動將舊版單張照片字串無痛遷移為多張照片 JSON 格式。

---

## 架構說明（Flask MVC + 模組化原生前端）

```text
run.py                       入口：建立 Flask App 並啟動 0.0.0.0:8599
config.py                    路徑（DB / media）、車種與保養項目預設、首次啟動預設車輛
app/
├── __init__.py              Flask Application Factory (create_app)
├── models/                  Model 層：SQLite 短命連線管理、Schema 遷移與資料 CRUD
│   ├── database.py          SQLite context manager、vehicles / records / parts 建表與自動遷移
│   ├── vehicle.py           Vehicle dataclass + VehicleModel
│   ├── record.py            Record dataclass (photo_names 多圖清單) + RecordModel
│   └── part.py              Part dataclass (常用原廠零件庫) + PartModel
├── controllers/             Controller 層：業務邏輯、表單驗證、多檔照片寫入與磁碟清理
│   ├── record_controller.py 保養紀錄新增/編輯/刪除、多張照片保存與舊檔清理
│   ├── part_controller.py   原廠零件新增/編輯/刪除、零件圖片保存與清理
│   ├── vehicle_controller.py 車輛新增/設定修改/刪除（含該車紀錄、零件、AI 對話與所有圖片清理）
│   ├── ai_controller.py     AI 維修助手：SDK 對接、對話串 CRUD、附件、引擎設定與異步任務
│   └── backup_controller.py 一鍵備份（SQLite online backup + 媒體 zip）、舊備份清理
├── views/                   View 層（Flask Blueprints）：頁面路由與 RESTful JSON API
│   ├── page_routes.py       首頁渲染 (/)、媒體檔案路由 (/media/<filename>)、內建 SVG Favicon
│   └── api_routes.py        /api/bootstrap、/api/vehicles、/api/records、/api/parts、/api/ai、/api/backup 等端點
├── templates/
│   ├── index.html           主頁面 HTML5 結構（含保養表單、履歷表、零件庫卡片、燈箱與管理彈窗）
│   └── print_record.html    可列印保養履歷單（/api/vehicles/<id>/print 開啟）
└── static/
    ├── css/                 模組化 CSS（index.html 依序載入，cascade 順序 = 檔案順序）
    │   ├── fonts.css        自架字型 @font-face（Inter & JetBrains Mono woff2）
    │   ├── base.css         設計變數 (:root)、reset、body、.hidden、.ic 圖示
    │   ├── layout.css       頂部導覽列、車輛分頁、工作站雙欄布局
    │   ├── components.css   徽章/按鈕、表單、快速零件、照片牆、KPI 卡、subtabs
    │   ├── records.css      履歷工單表、原廠料件庫卡片、空狀態
    │   ├── overlays.css     彈窗、全螢幕燈箱、Toast
    │   ├── responsive.css   響應式斷點（1024px / 640px）
    │   ├── ai-assistant.css AI 維修助手（SDK 模式）面板與對話 UI
    │   └── inventory.css    保養到期提醒 chips、零件庫存管理
    ├── sw.js                Service Worker（由 Flask `/sw.js` 路由提供，版本號與預快取清單由伺服器注入）
    └── js/                  模組化 ES6 JavaScript
        ├── main.js          主程式入口與分頁協調器
        ├── api.js           Fetch REST API 封裝（含待傳佇列逐項同步）
        ├── state.js         前端狀態管理 Store
        ├── icons.js         內建 SVG 圖示庫（Lucide 線性風格、零外部依賴）
        ├── offlineStore.js  IndexedDB 離線待傳佇列（outbox）：存檔、疊加顯示、取消
        └── ui/
            ├── recordForm.js   保養紀錄表單（多圖預覽/刪減、從零件庫快速帶入、離線存 outbox）
            ├── recordList.js   保養履歷明細表與篩選搜尋
            ├── partLibrary.js  常用原廠零件庫卡片牆與新增/編輯彈窗
            ├── vehicleModal.js 車輛管理彈窗（新增/改設定/刪除）
            ├── aiAssistant.js  AI 維修助手面板（對話串、Markdown 渲染、附件上傳）
            ├── lightbox.js     全螢幕多圖輪播燈箱
            ├── toast.js        Toast 訊息通知與工具函式
            ├── pwa.js          PWA：SW 註冊、安裝 App 按鈕、離線狀態列、重連自動同步
            └── focusManager.js 共享 Modal/抽屜焦點管理（a11y：Esc 關最上層、焦點還原）
```

### 資料流

```text
手機/桌機瀏覽器
  ES6 模組 (main.js → api.js)          離線時 → offlineStore.js (IndexedDB outbox)
        │ REST JSON / multipart              │ 重連後 pwa.js syncOutbox() 逐項重發
        ▼                                     ▼ （同一組 REST 端點，帶 client_uuid）
Flask  Views (page_routes / api_routes)
        ▼
Controllers (record / part / vehicle / ai / backup)   業務邏輯、驗證、照片寫入與清理
        ▼
Models (database / vehicle / record / part)           SQLite 短命連線、Schema 遷移
        ▼
garage_maintenance.db  +  maintenance_media/
```

### PWA 與離線同步

- **Service Worker**：`sw.js` 由 Flask `/sw.js` 路由提供，伺服器依 `static/` 與 `index.html` 的檔案內容雜湊自動注入 `__CACHE_VERSION__` 與 `__PRECACHE_URLS__`（App Shell 清單）——任何前端檔案變更即自動換版，不用手動改版本號。
- **快取策略**：

| 資源 | 策略 |
|------|------|
| App Shell（`/`、`/static/*`） | Cache-First（版本雜湊保證更新） |
| GET 資料 API（bootstrap、dashboard、AI 對話紀錄） | Network-First（4 秒逾時）→ 快取回退 |
| `/media/*` 照片 | Stale-While-Revalidate（LRU 上限 300 張） |
| 所有寫入（紀錄、零件、AI、備份、列印） | 不攔截，直接走網路 |

- **離線編輯**：離線時新增的保養紀錄（含壓縮後照片 Blob）、新增零件、里程／庫存增減先存入手機 IndexedDB 的 `outbox`，畫面上以「待上傳」疊加顯示，上傳前可取消。
- **自動同步**：`pwa.js` 偵測到重連（`/api/health`）後自動逐項重發待傳佇列，走的是**同一組正常 REST 端點**；每項帶 `client_uuid`，伺服器以之冪等去重——`records` / `parts` 用 `client_uuid` 欄位查重，庫存增減用 `sync_mutations` 表記錄已執行的 UUID——因此重傳、重啟、同步中斷都不會重複寫入。

---

## 測試

內建 pytest（使用 `tmp_path` 臨時 DB 與 media 目錄，不碰正式資料）：

```powershell
.venv\Scripts\python.exe -m pytest
```

| 檔案 | 涵蓋 |
|------|------|
| `tests/test_record.py` | 保養到期提醒規則（里程/日期的 overdue、soon、ok 判定）、里程自動同步與 RecordModel 查詢 |
| `tests/test_inspection.py` | 道路交通安全規則第 44 條定期車檢與 ≤250cc 機車排氣檢驗到期計算與邊界測試 |
| `tests/test_pwa_sync.py` | PWA 路由（manifest / sw.js / health）與離線佇列去重（紀錄、零件、庫存 delta 的 client_uuid 冪等） |
| `tests/test_api_and_backup.py` | 一鍵備份脫敏與路徑穿越防呆、紀錄照片清理與里程回調、非法副檔名拒絕、API 驗證與 CSV 防公式注入 |

---
