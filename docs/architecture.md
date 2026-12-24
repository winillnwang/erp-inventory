# 架構與資料模型

## 應用分層

```mermaid
flowchart LR
    Web["Django Templates · Session／CSRF"] --> Views["Django Views · Forms"]
    Client["API Client · JWT"] --> DRF["DRF ViewSets · Serializers"]
    Views --> Services["進銷存服務層"]
    DRF --> Services
    Services --> ORM["Django ORM · 交易與列鎖定"]
    ORM --> PG[("PostgreSQL 18")]
```

瀏覽器與 API 共用服務層。表單或 Serializer 驗證輸入格式及基本資料，服務層在交易內檢查即時庫存、過帳上限與單據狀態，資料庫約束負責守住唯一性與數量方向。

## 資料關係

```mermaid
erDiagram
    PARTNER ||--o{ ORDER : "往來對象"
    WAREHOUSE ||--o{ ORDER : "收出貨倉"
    ORDER ||--|{ ORDER_LINE : "明細"
    PRODUCT ||--o{ ORDER_LINE : "商品"
    PRODUCT ||--o{ STOCK_BALANCE : "庫存"
    WAREHOUSE ||--o{ STOCK_BALANCE : "倉別"
    STOCK_BALANCE ||--o{ MOVEMENT : "異動"
    ORDER_LINE o|--o{ MOVEMENT : "單據來源"
    PRODUCT ||--o{ TRANSFER : "調撥品項"
    WAREHOUSE ||--o{ TRANSFER : "來源倉"
    WAREHOUSE ||--o{ TRANSFER : "目的倉"
    TRANSFER o|--|{ MOVEMENT : "調撥來源"
```

- `StockBalance` 以商品與倉庫組合作為唯一鍵。查詢庫存依餘額讀取，`audit_stock` 可將異動加總對照餘額。
- `Movement` 保留異動後數量、來源及操作者。收貨、出貨與退貨連結原單明細。調撥連結同一張調撥單，來源與目的各一筆。
- `OrderLine` 分別記錄已過帳及已退貨。每種操作的上限從已過帳數量推導。結單停止後續履約並保留原有的退貨權利。

## 併發與失敗處理

1. 單據過帳先鎖原單，再依商品 ID 排序處理各倉餘額。結單使用相同的原單鎖，過帳與結單會依先取得鎖的操作排序。
2. 調撥依倉庫 ID 固定鎖定來源和目的餘額，降低雙向調撥互相等待的可能性。
3. 更新後庫存小於零時服務回傳業務錯誤，資料庫交易回滾本次相關更新與異動。整合測試用兩條資料庫連線證明兩筆出貨無法重複扣取同一份庫存。
4. 盤點提交帶有讀取時的庫存數量，過帳前再核對。盤點畫面開啟後若發生出入庫，使用者須以最新庫存重新確認。

## 權限

| 群組 | 可操作 |
| --- | --- |
| 唯讀查詢 | 工作台、單據、庫存與異動查詢 |
| 主檔管理 | 基本資料建檔與編輯，商品以商品編號及單位識別 |
| 採購、業務 | 建立及結束各自的單據 |
| 倉管 | 確認收出貨與退貨、期初及盤點、調撥 |
| 管理員 | 管理人員與群組，可完整展示所有流程 |

可為同一帳號配置多個群組。API 可用 JWT 顯示相同角色的操作結果，也可使用 Django 工作台的 session 與 CSRF 驗證。
