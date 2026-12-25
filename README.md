# 企業 ERP 營運管理平台

[![ERP checks](https://github.com/winillnwang/erp-inventory/actions/workflows/ci.yml/badge.svg)](https://github.com/winillnwang/erp-inventory/actions/workflows/ci.yml)

面向零售組裝商的 ERP 作品。以一批旅行支架為例，原料收貨後進入製令，完工後從成品倉出貨，最後進入應收、應付與總帳。每筆庫存異動和傳票都可從工作台回查來源單據。

[面試操作腳本](docs/demo.md) · [架構與資料模型](docs/architecture.md) · [本機啟動](#本機啟動) · [測試與對帳](#測試與對帳)

![營運總覽，包含採購與銷售待辦、製令、庫存警示與應收應付](docs/screenshots/dashboard.png)

## 一筆交易如何走完整個 ERP

展示資料模擬向供應商採購鋁片與紙套，組裝旅行支架，再出貨給零售通路。可按下面的順序操作，也可使用[十分鐘面試腳本](docs/demo.md)。

| 階段 | 可操作的流程 | 展示結果 |
| --- | --- | --- |
| 採購與付款 | 草稿、送簽、異人核准、收貨、請款及部分付款 | 請款 530 元，支付 300 元，應付餘額 **230 元** |
| 製造與成本 | 查 BOM、發放製令、檢視缺料、分批完工並追查成本傳票 | 計畫 12 組，已完工 **8 組**，剩餘製令缺紙套 2 個 |
| 銷售與收款 | 出貨、請款、良品退貨、折讓沖抵及收款 | 請款 425 元，折讓 85 元、收款 200 元，應收餘額 **140 元** |
| 總帳與報表 | 追查來源傳票、檢視帳齡、試算表、損益與資產負債 | 借貸平衡，展示期間的本期損益 **142 元** |

<details>
<summary>查看製令、財務報表及其他操作畫面</summary>

![製令明細與缺料數量](docs/screenshots/manufacturing.png)

![損益表與資產負債表](docs/screenshots/finance.png)

[跨倉調撥明細](docs/screenshots/transfer.png) · [手機版營運總覽](docs/screenshots/mobile.png)

</details>

## 作品重點

| 實際問題 | 系統做法 |
| --- | --- |
| 簽核中的單據被改動，或由同一人送簽與核准 | 草稿用版本號阻止舊表單覆寫。送簽、退回、核准及作廢都保存操作者、時間與當時的單據內容。 |
| 兩張出貨單同時扣同一筆庫存 | PostgreSQL 列鎖讓每筆交易依最新庫存判斷。多品項過帳若其中一項不足，該批異動一併回滾。 |
| BOM 更新後難以追溯舊製令用量 | 製令保存建單時的 BOM 用量快照。完工時一起過帳領料、成品入庫與標準成本結轉。 |
| 請款、收付款和總帳難以互相核對 | 請款及折讓依已過帳的收出貨與退貨量計算。傳票可回查來源，對帳命令可核對存貨與應收應付控制科目。 |

其他日常作業包含主檔維護、分批收出貨、退貨與結單、盤點、跨倉調撥、補貨提醒、手動傳票與沖銷，以及帳齡和試算表 CSV 匯出。

## 技術與專案結構

瀏覽器端使用 Django Templates、CSS 和原生 JavaScript。REST API 使用 Django REST Framework、Simple JWT 和 OpenAPI。Web 與 API 共用服務層，由 Django ORM 和 PostgreSQL 18 處理資料約束、交易與列鎖。CI 固定使用 Python 3.14 與 Django 6.1。

| 目錄 | 職責 |
| --- | --- |
| [`inventory/`](inventory/) | 主檔、採購與銷售單據、簽核、庫存餘額與異動 |
| [`manufacturing/`](manufacturing/) | BOM、製令、缺料與完工批次 |
| [`finance/`](finance/) | 傳票、帳款、收付款、對帳及報表 |
| [`templates/`](templates/) · [`static/`](static/) | 瀏覽器工作台與表單 |
| [`tests/`](tests/) | PostgreSQL 整合測試、瀏覽器入口測試及併發過帳測試 |

各模組的資料關聯、分錄方向與角色分工見[架構文件](docs/architecture.md)。

## 本機啟動

以下命令在 Windows PowerShell 執行。先取得儲存庫的讀取權限，再下載程式並安裝依賴。

```powershell
git clone https://github.com/winillnwang/erp-inventory.git
Set-Location erp-inventory
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

在 PostgreSQL 18 建立 ERP 專用登入角色與由該角色擁有的空資料庫。依照 [`.env.example`](.env.example) 填好 `DB_NAME`、`DB_USER`、`DB_PASSWORD`、`DB_HOST` 與 `DB_PORT`。本機可將 `DJANGO_DEBUG` 設為 `true`。以下指令可產生 `DJANGO_SECRET_KEY`，將輸出填入自己的 `.env`。

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

完成設定後，套用遷移、載入角色，並建立展示用管理員。密碼在建立帳號時輸入。

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_roles
.\.venv\Scripts\python.exe manage.py createsuperuser --username erp_demo
.\.venv\Scripts\python.exe manage.py seed_platform --operator erp_demo
.\scripts\start-local.ps1
```

在專用展示資料庫執行 `seed_platform`。案例全部使用虛構資料，同一個資料庫重跑時會識別已建立的案例。

| 入口 | 用途 |
| --- | --- |
| [ERP 工作台](http://127.0.0.1:8000/) | 瀏覽採購、製造、銷售與財務流程 |
| [帳號管理](http://127.0.0.1:8000/manage/) | 建立操作帳號、分配職務群組 |
| [Swagger UI](http://127.0.0.1:8000/api/docs/) | 以工作人員帳號登入後查看 REST API |

## 測試與對帳

[GitHub Actions](https://github.com/winillnwang/erp-inventory/actions) 會在推送及 PR 時驗證 Django 設定、遷移一致性、OpenAPI 結構與 PostgreSQL 整合測試。測試涵蓋異人核准、舊版本更新、併發扣庫、缺料回滾、重複收款參考號及跨模組對帳。

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py spectacular --validate --fail-on-warn --file openapi.yml
.\.venv\Scripts\python.exe -m pytest -q
```

pytest 使用獨立 PostgreSQL 測試資料庫。執行測試時請使用有建立測試資料庫權限的開發角色。

載入展示案例後，可以直接對來源資料執行兩項核對。

```powershell
.\.venv\Scripts\python.exe manage.py audit_stock
.\.venv\Scripts\python.exe manage.py audit_finance
```

`audit_stock` 將庫存異動加總後與各倉庫餘額比對。`audit_finance` 核對傳票借貸、存貨價值、應收、應付和暫估應付。

## 業務範圍

作品以單一法人、TWD、整數數量、固定標準成本與單階製令過帳為模型。帳款單屬於內部請款與折讓紀錄。電子發票、營業稅申報、多幣別、工時成本和多階 MRP 可在此基礎上擴充。
