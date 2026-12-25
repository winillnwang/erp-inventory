# ERP 企業進銷存、製造與財務管理平台

[![ERP checks](https://github.com/winillnwang/erp-inventory/actions/workflows/ci.yml/badge.svg)](https://github.com/winillnwang/erp-inventory/actions/workflows/ci.yml)

以零售組裝商為情境，串接原料採購、庫存、製令、成品銷售與財會。可以從應收或總帳回到收付款、來源單、原料與完工異動。

## 展示入口

![跨部門營運總覽](docs/screenshots/dashboard.png)

[製令與缺料](docs/screenshots/manufacturing.png) · [財務報表](docs/screenshots/finance.png) · [手機版](docs/screenshots/mobile.png)

[現場操作腳本](docs/demo.md) · [架構與資料模型](docs/architecture.md) · [GitHub Actions](https://github.com/winillnwang/erp-inventory/actions)

| 模組 | 可操作的流程 |
| --- | --- |
| 基本資料 | 商品、原料、成品、標準成本、安全庫存、往來對象及倉庫 |
| 採購與銷售 | 草稿修改、送簽、退回、異人核准、作廢、分批收出貨、退貨、結單 |
| 進銷存 | 期初、盤點、跨倉調撥、補貨提醒、數量與來源追溯 |
| 製造 | BOM 版本、製令、用料快照、缺料、發放、分批完工、標準成本結轉 |
| 應收與應付 | 依已收出貨數量請款、退款與折讓、折讓沖抵、部分收付款、指定日帳齡 |
| 總帳 | 來源單據自動分錄、手動傳票與沖銷、試算表、損益表及資產負債表 |
| 系統與驗證 | 角色權限、Django Session、JWT、OpenAPI、CSV 匯出、PostgreSQL pytest 與 GitHub Actions |

## 快速啟動

技術組合沿用工單系統的 PostgreSQL 版本。CI 使用 Python 3.14、Django 6.1、DRF 和 PostgreSQL 18。工作台用 Django Templates、CSS 與原生 JavaScript。

1. 啟動 PostgreSQL，建立 ERP 專用登入角色和由該角色擁有的空資料庫。
2. 複製 `.env.example` 為 `.env`，輸入 ERP 專用資料庫設定，並設定新的 `DJANGO_SECRET_KEY`。本機開發可啟用 `DJANGO_DEBUG=true`。
3. 在專案根目錄執行以下命令。建立管理員後，把範例帳號 `erp_demo` 改為實際建立的帳號。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_roles
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py seed_platform --operator erp_demo
.\scripts\start-local.ps1
```

`seed_platform` 適合於專用空白資料庫，會建立虛構採購、製造與銷售案例。重複執行會保留該案例的原有紀錄。會計科目由遷移初始化。工作台、帳號管理和 Swagger 的地址分別為 [本機首頁](http://127.0.0.1:8000/)、[Django 管理台](http://127.0.0.1:8000/manage/) 和 [Swagger](http://127.0.0.1:8000/api/docs/)。

## 驗證

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py spectacular --validate --fail-on-warn --file openapi.yml
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py audit_stock
.\.venv\Scripts\python.exe manage.py audit_finance
```

pytest 使用可建立測試資料庫的開發角色，在 PostgreSQL 建立獨立測試資料庫。展示案例可重現應付 230 元、應收 140 元、製令完工 8 組和本期損益 142 元，並以兩個 audit 命令核對來源單與總帳。

本作品以單一法人、TWD、整數數量、固定標準成本和單階製令過帳為範圍。供應商請款是內部帳款單，台灣電子發票、營業稅申報、多幣別、工時成本與多階 MRP 屬後續模組。既有零成本品項保留原數量歷史，展示情境使用有期初成本的新料號。
