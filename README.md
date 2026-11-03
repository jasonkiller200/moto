# 頂級黑手智慧車庫管理系統（家庭多車保養紀錄）

這是一個給家庭使用的「多車保養紀錄」小型 Web app：在桌機上以區域網路（LAN）跑 Streamlit server，家中成員用手機瀏覽器連進 `http://192.168.50.171:8599` 就能即時新增、查詢與管理每一輛車的保養紀錄（油品、里程、花費、發票／施工照片）。

適合「一個家、好幾輛車」的情境——不用各自裝 app、不用雲端帳號，資料全部落在家裡這台電腦的 SQLite 資料庫與本機資料夾，離線也能用。

## 功能列表

- **新增保養紀錄**：側邊欄輸入日期、里程、保養項目、油品／零件規格、花費與備註
- **編輯保養紀錄**：在履歷頁點「✏️ 編輯此紀錄」，表單自動回填，修改後儲存
- **刪除保養紀錄**：勾選確認後刪除，連同該筆照片檔案一起清掉
- **照片憑證上傳**：拍發票或施工相片上傳（jpg / png / jpeg），檔案存到 `maintenance_media/`，檔名自動加上車輛 ID、里程與日期並去重，避免覆蓋
- **車輛管理**（主畫面「🚗 車輛管理」展開區）：
  - 新增車輛（名稱、車種：機車／汽車，機車可勾選是否使用齒輪油）
  - 修改保養項目清單（每行一項）、預設油品規格、齒輪油設定
  - 刪除車輛（連同該車所有紀錄與照片檔案一併刪除）
- **每車累計統計**：每個車輛的履歷 tab 顯示「累計保養次數」與「累計保養花費」
- **里程預設帶上一筆**：新增紀錄時，里程欄位自動帶入該車最近一次的保養里程
- 其他：每車獨立分頁的履歷查詢（依里程新→舊排序）、儲存後的提示訊息（flash）、
  舊版資料庫自動遷移（補欄位、cost 轉 REAL）、首次啟動自動建立預設車輛（光陽 G7、我的汽車、女友的機車）

## 執行方式

需求：Windows 桌機、Python 3.11+（開發環境為 Python 3.11.15、Streamlit 1.66.1）。

```powershell
cd D:\ai_develop\moto

# 1. 建立虛擬環境（若尚未建立）
python -m venv .venv

# 2. 安裝依賴
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 啟動（綁定所有網路介面，讓手機連得進來）
.venv\Scripts\streamlit.exe run run.py --server.address 0.0.0.0 --server.port 8599
```

- 桌機開 `http://localhost:8599`
- 手機（同一個 Wi-Fi／LAN）開 `http://192.168.50.171:8599`
- 若只想本機自用，省略 `--server.address` / `--server.port` 即可（預設 8501）

> 啟動時 `run.py` 會先呼叫 `init_db()`（建表＋舊 schema 遷移＋首次 seed，冪等），再進 Streamlit 主程式。

## 資料存放

| 位置 | 內容 |
|------|------|
| `garage_maintenance.db` | SQLite 資料庫，含 `vehicles`（車輛主檔、保養項目清單、預設油品）與 `records`（保養紀錄）兩張表 |
| `maintenance_media/` | 上傳的發票／施工照片，檔名格式 `v{車ID}_{里程}_{日期}_{原檔名}` |

兩者都固定放在專案根目錄（由 `config.py` 的 `BASE_DIR` 決定，不依賴執行時的工作目錄）。備份只要複製這兩個東西即可。

> 注意：不要手動刪除或搬動 `garage_maintenance.db` 與 `maintenance_media/` 內的檔案，否則履歷裡的照片會失效。

## 架構說明（MVC）

```
run.py                 入口：init_db() → app.views.main_view.run()
config.py              路徑（DB / media）、車種與保養項目預設、首次啟動預設車輛
app/
├── models/            Model 層：資料與 CRUD，不碰 UI
│   ├── database.py    SQLite context manager（短命連線、自動 commit/rollback）、
│   │                  schema 建立、舊版 schema 遷移、預設車輛 seed
│   ├── vehicle.py     Vehicle dataclass + VehicleModel（all/get/create/update_settings/
│   │                  photo_names/delete）
│   └── record.py      Record dataclass + RecordModel（get/for_vehicle/latest_odometer/
│                      create/update/photo_name/delete）
├── controllers/       Controller 層：業務邏輯，呼叫 models、不碰 Streamlit
│   ├── record_controller.py  紀錄存檔（新增/編輯）、刪除、照片檔案寫入與清理、
│   │                         檔名消毒與去重、照片取代時刪舊檔
│   └── vehicle_controller.py 車輛新增（重名檢查）、保養設定更新、
│                             刪除車輛（含其紀錄與照片）
└── views/             View 層：Streamlit UI，只負責呈現，業務邏輯一律走 controllers
    ├── __init__.py          flash()（一次性提示訊息，存 session_state）
    ├── main_view.py         組裝整頁：標題、flash、車輛 tabs（履歷）
    ├── record_form_view.py  側邊欄新增／編輯表單（里程預設帶上一筆、編輯回填、
    │                        切換車輛重設、存後重設）
    ├── record_list_view.py  每輛車的履歷 tab：累計統計、明細表、照片檢視、編輯／刪除
    └── vehicle_mgmt_view.py 主畫面「車輛管理」展開區：新增／改設定／刪除車輛
```

分層重點：**views** 只處理 widget 與版面；**controllers** 處理「存檔／刪檔／檔名去重／錯誤訊息」等業務規則；**models** 只做 SQL 與資料轉換。資料流單向：View → Controller → Model → SQLite，回傳值或 flash 訊息再由 View 呈現。
