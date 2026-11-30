param(
    [int]$Port = 8000,
    [switch]$RebuildFrontend
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FrontendDir = Join-Path $RepoRoot "frontend"
$DistIndex = Join-Path $FrontendDir "dist\index.html"

if ($RebuildFrontend -or -not (Test-Path $DistIndex)) {
    Write-Host "[FishCompass] Building Vue 3 frontend..."
    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        npm --prefix $FrontendDir install
    }
    npm --prefix $FrontendDir run build
}

Write-Host "[FishCompass] Starting local workbench at http://127.0.0.1:$Port"
$env:PYTHONPATH = Join-Path $RepoRoot "backend"
python -m uvicorn app.main:app --app-dir (Join-Path $RepoRoot "backend") --host 127.0.0.1 --port $Port
