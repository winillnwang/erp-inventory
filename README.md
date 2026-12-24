# ERP 進銷存管理系統

使用 Django Templates、CSS 與原生 JavaScript 提供瀏覽器操作，並以 Django REST Framework 提供相同進銷存作業的 API。庫存與單據資料存放在獨立的 PostgreSQL 18 資料庫。

## 本機啟動

1. 啟動 PostgreSQL 18，為 ERP 建立專用的登入角色與一個由該角色擁有的空資料庫。
2. 在專案根目錄將 `.env.example` 複製為 `.env`，填入專用的資料庫設定及隨機的 `DJANGO_SECRET_KEY`。可用 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 產生金鑰。本機開發請設定 `DJANGO_DEBUG=true`。
3. 在 PowerShell 執行以下指令。專案已建好 `.venv` 時，可直接從安裝依賴或遷移開始。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py setup_roles
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

開啟 [ERP 工作台](http://127.0.0.1:8000/)。在 [帳號管理](http://127.0.0.1:8000/manage/) 建立操作帳號，並分配主檔管理、採購、業務、倉管或唯讀查詢群組。可以為同一帳號配置多個群組。

## 首版操作

1. 建立商品、倉庫、供應商與客戶。
2. 採購單確認收貨時增加庫存，銷售單確認出貨時減少庫存。兩種單據均支援多項商品及分批過帳。
3. 從來源單據登錄退貨。可退量以已過帳且尚未退貨的數量為上限。銷售退貨適用於可重新入庫的商品。
4. 在庫存管理選定倉庫後，登錄期初庫存或盤點調整。異動明細會顯示過帳時間、人員、異動後庫存與來源單據。
5. 管理員可在 [Swagger](http://127.0.0.1:8000/api/docs/) 查看 API。API 用戶端可由 `/api/token/` 取得 JWT，並以 `/api/token/refresh/` 更新存取權杖。

首版按整數管理庫存，單據價格以新台幣顯示。單據成立時不預留庫存，退貨也不會自動重開原單的待收貨或待出貨數量。

## 驗證

使用有建立測試資料庫權限的獨立開發角色執行 `.\.venv\Scripts\python.exe -m pytest -q`。測試使用 PostgreSQL 自動建立的獨立測試資料庫。GitHub Actions 的驗證版本為 Python 3.14 與 PostgreSQL 18。
