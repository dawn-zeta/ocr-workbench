@echo off
chcp 65001 >nul
setlocal

set "OCR_RUNTIME=%~dp0server\data\runtime.json"
set "OCR_STOP_FLAG=%~dp0server\data\shutdown.request"

if not exist "%OCR_RUNTIME%" (
  echo [提示] OCR 识别核算工作台当前未在运行。
  exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference = 'Stop'; try { $r = Get-Content -Raw -Encoding UTF8 -LiteralPath $env:OCR_RUNTIME | ConvertFrom-Json; $id = 0; if (-not [int]::TryParse([string]$r.pid, [ref]$id) -or $id -le 0) { exit 5 }; $p = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $id); if ($null -eq $p) { exit 3 }; if ($p.CommandLine -notmatch 'app\.launcher') { exit 4 }; New-Item -ItemType File -Force -Path $env:OCR_STOP_FLAG | Out-Null; $deadline = (Get-Date).AddSeconds(5); while ((Get-Process -Id $id -ErrorAction SilentlyContinue) -and ((Get-Date) -lt $deadline)) { Start-Sleep -Milliseconds 100 }; if (Get-Process -Id $id -ErrorAction SilentlyContinue) { Remove-Item -LiteralPath $env:OCR_STOP_FLAG -Force -ErrorAction SilentlyContinue; & taskkill.exe /PID $id /T /F | Out-Null; if ($LASTEXITCODE -ne 0 -and (Get-Process -Id $id -ErrorAction SilentlyContinue)) { exit 6 } }; exit 0 } catch { Remove-Item -LiteralPath $env:OCR_STOP_FLAG -Force -ErrorAction SilentlyContinue; exit 2 }"
set "RESULT=%errorlevel%"

if "%RESULT%"=="0" (
  del /q "%OCR_RUNTIME%" >nul 2>nul
  del /q "%OCR_STOP_FLAG%" >nul 2>nul
  echo [完成] OCR 识别核算工作台已关闭。
  exit /b 0
)

if "%RESULT%"=="3" (
  del /q "%OCR_RUNTIME%" >nul 2>nul
  del /q "%OCR_STOP_FLAG%" >nul 2>nul
  echo [提示] 应用未在运行，已清理过期的运行状态。
  exit /b 0
)

if "%RESULT%"=="4" (
  del /q "%OCR_RUNTIME%" >nul 2>nul
  del /q "%OCR_STOP_FLAG%" >nul 2>nul
  echo [提示] 未找到运行中的应用进程，已清理过期的运行状态。
  exit /b 0
)

if "%RESULT%"=="5" (
  echo [错误] 运行状态文件无效，请手动关闭运行 start.bat 的窗口。
  pause
  exit /b 1
)

echo [错误] 关闭应用失败，请手动关闭运行 start.bat 的窗口。
pause
exit /b 1
