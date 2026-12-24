# ERP 進銷存管理系統

[![ERP checks](https://github.com/winillnwang/erp-inventory/actions/workflows/ci.yml/badge.svg)](https://github.com/winillnwang/erp-inventory/actions/workflows/ci.yml)

一套可操作的進銷存系統，模擬小型零售商從採購、出貨到跨倉補貨的日常工作。每筆庫存增減都能追溯到商品、倉庫、作業人員與來源單據。

## 面試展示

![ERP 營運總覽，顯示待收貨、待出貨、低庫存與近期單據](docs/screenshots/dashboard.png)

[跨倉調撥畫面](docs/screenshots/transfer.png) · [手機版畫面](docs/screenshots/mobile.png)

[五分鐘操作腳本](docs/demo.md) · [架構與資料模型](docs/architecture.md) · [GitHub Actions](https://github.com/winillnwang/erp-inventory/actions)

| 作業 | 展示內容 |
| --- | --- |
| 基本資料 | 商品、客戶、供應商、倉庫及安全庫存建檔與維護 |
| 採購與銷售 | 多品項單據、分批收貨／出貨、原單退貨、結束未完成數量 |
| 庫存 | 期初盤點、盤差過帳、跨倉調撥、低庫存提示、異動追溯 |
| 帳號與 API | Django 登入、角色權限、JWT、OpenAPI／Swagger |
| 驗證 | PostgreSQL 整合測試、併發扣庫測試、庫存餘額對帳、GitHub Actions |

### 這個專案處理的三個問題

- **避免超賣。** 兩筆出貨競爭同一庫存時，交易會鎖定該商品與倉庫的餘額。先完成的交易更新庫存，後續交易依最新餘額判斷。
- **防止單據過帳一半。** 多品項出貨有任一商品不足時，整張單的本次過帳會回滾。調撥的來源扣庫、目的入庫與兩筆異動也在同一交易內完成。
- **保留稽核線索。** 結單保留操作者、時間與原因，原單品項仍可按已過帳且尚未退貨的數量退貨。庫存異動保留來源與異動後餘額，可用 `audit_stock` 對帳。

## 本機啟動

環境為 Python 3.14、Django 6.1、Django REST Framework、PostgreSQL 18，頁面使用 Django Templates 與原生 JavaScript。CI 固定 Python 3.14。

1. 啟動 PostgreSQL，建立一個 ERP 專用登入角色與由該角色擁有的空資料庫。
2. 在專案根目錄把 `.env.example` 複製成 `.env`，填入資料庫設定。用 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 產生 `DJANGO_SECRET_KEY`。本機開發設定 `DJANGO_DEBUG=true`。
3. 在 PowerShell 執行以下命令。已有 `.venv` 時可從資料庫遷移開始。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_roles
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py seed_demo --operator erp_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

把 `erp_demo` 換成前一步建立的帳號。Windows 環境完成設定後，可從專案根目錄執行 `.\scripts\start-local.ps1` 重新開啟工作台。建議在專用的展示資料庫執行 `seed_demo`。它使用虛構的商品和往來對象，重複執行會保留已建立的展示資料。

- [ERP 工作台](http://127.0.0.1:8000/)
- [帳號管理](http://127.0.0.1:8000/manage/)
- [Swagger](http://127.0.0.1:8000/api/docs/)，以工作人員帳號登入後查看

## 測試與資料核對

```powershell
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py spectacular --validate --fail-on-warn --file openapi.yml
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe manage.py audit_stock
```

pytest 使用 Django 自動建立的 PostgreSQL 測試資料庫。請用可建立測試資料庫的開發角色執行測試。日常 ERP 帳號所用的資料庫角色只需能存取專案資料庫。

目前以單一貨幣 TWD 與整數庫存為範圍。接單至出貨期間採事實庫存管理，退貨需為可回庫商品。財會、稅務、批號效期與庫存成本核算屬後續擴充。
