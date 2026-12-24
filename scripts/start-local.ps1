$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$cluster = Join-Path $root 'data\postgres'

if (-not (Test-Path -LiteralPath $python)) {
    throw '請先依 README 建立 .venv 並安裝依賴。'
}
if (-not (Test-Path -LiteralPath (Join-Path $root '.env'))) {
    throw '請先依 README 建立 .env 並填寫本機資料庫設定。'
}
if (Test-Path -LiteralPath (Join-Path $cluster 'PG_VERSION')) {
    $pgCtl = Get-Command pg_ctl -CommandType Application
    & $pgCtl.Source -D $cluster status
    if ($LASTEXITCODE -eq 3) {
        & $pgCtl.Source -D $cluster -l (Join-Path $root 'data\postgres.log') -w start
    }
    if ($LASTEXITCODE -ne 0) {
        throw '無法啟動專案的本機 PostgreSQL。'
    }
}

Push-Location -LiteralPath $root
try {
    & $python manage.py runserver 127.0.0.1:8000
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
