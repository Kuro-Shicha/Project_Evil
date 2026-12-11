param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$NewWindow
)

$ErrorActionPreference = "Stop"

$RootDir = $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"

# Resolve backend runner (prefer local .venv uvicorn for fast offline startup, fallback to uv)
$VenvUvicorn = Join-Path $BackendDir ".venv\Scripts\uvicorn.exe"
$UvCmd = Get-Command uv -ErrorAction SilentlyContinue

if (Test-Path $VenvUvicorn) {
    $BackendExe = $VenvUvicorn
    $BackendArgs = @("app.main:app", "--reload", "--port", "$BackendPort")
    $BackendWorkDir = $BackendDir
} elseif ($UvCmd) {
    $BackendExe = $UvCmd.Source
    $BackendArgs = @("run", "--directory", $BackendDir, "uvicorn", "app.main:app", "--reload", "--port", "$BackendPort")
    $BackendWorkDir = $RootDir
} else {
    Write-Error "Neither 'backend\.venv\Scripts\uvicorn.exe' nor 'uv' was found. Run 'uv sync --directory backend' first."
    exit 1
}

# Resolve frontend runner
$NpmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $NpmCmd) {
    Write-Error "'npm.cmd' was not found in PATH. Please install Node.js 20+."
    exit 1
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Error "'frontend\node_modules' not found. Run 'npm.cmd --prefix frontend install' first."
    exit 1
}

$FrontendExe = $NpmCmd.Source
$FrontendArgs = @("run", "dev", "--", "--port", "$FrontendPort")

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Project Evil - Dev Launcher" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Backend : http://127.0.0.1:$BackendPort" -ForegroundColor Green
Write-Host "  API Docs: http://127.0.0.1:$BackendPort/docs" -ForegroundColor Green
Write-Host "  Frontend: http://localhost:$FrontendPort" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Cyan

if ($NewWindow) {
    $backendCommand = "Set-Location '$BackendWorkDir'; `$Host.UI.RawUI.WindowTitle = 'Project Evil - Backend'; & '$BackendExe' $($BackendArgs -join ' ')"
    $frontendCommand = "Set-Location '$FrontendDir'; `$Host.UI.RawUI.WindowTitle = 'Project Evil - Frontend'; & '$FrontendExe' $($FrontendArgs -join ' ')"

    Start-Process powershell -ArgumentList "-NoExit", "-Command", $backendCommand | Out-Null
    Start-Process powershell -ArgumentList "-NoExit", "-Command", $frontendCommand | Out-Null

    Write-Host "Started backend and frontend in separate windows." -ForegroundColor Yellow
    exit 0
}

function Stop-ProcessTree {
    param([int]$ProcessId)
    if ($ProcessId -gt 0) {
        & taskkill /PID $ProcessId /T /F 2>$null | Out-Null
    }
}

Write-Host "Starting backend and frontend... Press Ctrl+C to stop both.`n" -ForegroundColor Yellow

$backendProc = $null
$frontendProc = $null

try {
    $backendProc = Start-Process -FilePath $BackendExe -ArgumentList $BackendArgs -WorkingDirectory $BackendWorkDir -NoNewWindow -PassThru
    $frontendProc = Start-Process -FilePath $FrontendExe -ArgumentList $FrontendArgs -WorkingDirectory $FrontendDir -NoNewWindow -PassThru

    while ($true) {
        if ($backendProc.HasExited) {
            Write-Host "`n[Launcher] Backend exited with code $($backendProc.ExitCode). Stopping frontend..." -ForegroundColor Red
            break
        }
        if ($frontendProc.HasExited) {
            Write-Host "`n[Launcher] Frontend exited with code $($frontendProc.ExitCode). Stopping backend..." -ForegroundColor Red
            break
        }
        Start-Sleep -Milliseconds 300
    }
} finally {
    Write-Host "`n[Launcher] Shutting down services..." -ForegroundColor Yellow
    if ($frontendProc -and -not $frontendProc.HasExited) {
        Stop-ProcessTree -ProcessId $frontendProc.Id
    }
    if ($backendProc -and -not $backendProc.HasExited) {
        Stop-ProcessTree -ProcessId $backendProc.Id
    }
    Write-Host "[Launcher] All services stopped." -ForegroundColor Green
}
