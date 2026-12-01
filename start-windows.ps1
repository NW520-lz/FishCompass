param(
    [int]$Port = 8000,
    [switch]$RebuildFrontend,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$FrontendDir = Join-Path $RepoRoot "frontend"
$DistIndex = Join-Path $FrontendDir "dist\index.html"
$BaseUrl = "http://127.0.0.1:$Port"
$HealthUrl = "$BaseUrl/api/health"

function Test-FishCompassHealth {
    param([string]$Url)
    try {
        $resp = Invoke-RestMethod -Uri $Url -Method Get -TimeoutSec 2 -ErrorAction Stop
        return ($resp.status -eq "ok")
    } catch {
        return $false
    }
}

try {
    if ($OpenBrowser -and -not $RebuildFrontend -and (Test-FishCompassHealth -Url $HealthUrl)) {
        Write-Host "[FishCompass] Workbench is already running at $BaseUrl. Opening browser..."
        Start-Process $BaseUrl
        exit 0
    }

    if ($RebuildFrontend -or -not (Test-Path $DistIndex)) {
        Write-Host "[FishCompass] Building Vue 3 frontend..."
        if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
            npm --prefix $FrontendDir install
        }
        npm --prefix $FrontendDir run build
    }

    $VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path $VenvPython) {
        $PythonExe = $VenvPython
    } else {
        $PythonExe = "python"
    }

    if ($OpenBrowser) {
        $null = Start-Job -ScriptBlock {
            param($CheckUrl, $TargetUrl)
            for ($i = 0; $i -lt 40; $i++) {
                Start-Sleep -Milliseconds 500
                try {
                    $r = Invoke-RestMethod -Uri $CheckUrl -Method Get -TimeoutSec 2 -ErrorAction Stop
                    if ($r.status -eq "ok") {
                        Start-Process $TargetUrl
                        break
                    }
                } catch {}
            }
        } -ArgumentList $HealthUrl, $BaseUrl
    }

    Write-Host "[FishCompass] Starting local workbench at $BaseUrl"
    Write-Host "[FishCompass] Keep this window open while using FishCompass. Close it to stop the server."
    $env:PYTHONPATH = Join-Path $RepoRoot "backend"
    & $PythonExe -m uvicorn app.main:app --app-dir (Join-Path $RepoRoot "backend") --host 127.0.0.1 --port $Port
    if ($LASTEXITCODE -ne 0) {
        throw "Uvicorn exited with code $LASTEXITCODE"
    }
} catch {
    Write-Host "[FishCompass] Startup failed: $_" -ForegroundColor Red
    if ($OpenBrowser) {
        Read-Host "Press Enter to close"
    }
    exit 1
}
