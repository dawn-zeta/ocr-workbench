@echo off
chcp 65001 >nul
setlocal EnableExtensions
set "PYTHONUTF8=1"

cd /d "%~dp0"

set "NPM_REGISTRY=https://registry.npmmirror.com"
set "PYPI_MIRROR=https://pypi.tuna.tsinghua.edu.cn/simple"
set "PYPI_DIRECT=https://pypi.org/simple"
set "NODE_VERSION=24.20.0"
set "TOOLS_DIR=%LOCALAPPDATA%\OCRWorkbench\tools"
set "NODE_HOME=%TOOLS_DIR%\node-v%NODE_VERSION%-win-x64"

call :ensure_uv
if errorlevel 1 goto :fail
call :ensure_node
if errorlevel 1 goto :fail
call :ensure_pnpm
if errorlevel 1 goto :fail
call :check_data_dir

echo [1/3] 检查 Python 3.11+ 并同步后端依赖...
pushd "%~dp0server"
uv python find ">=3.11" >nul 2>nul
if errorlevel 1 (
  echo [环境] 未检测到 Python 3.11+，正在由 uv 自动下载安装...
  uv python install 3.12
  if errorlevel 1 (
    echo [错误] Python 自动安装失败，请检查网络后重试。
    goto :fail
  )
)
set "UV_DEFAULT_INDEX=%PYPI_MIRROR%"
uv sync
if errorlevel 1 (
  echo [提示] 国内镜像同步失败，尝试直连 PyPI 重试...
  set "UV_DEFAULT_INDEX=%PYPI_DIRECT%"
  uv sync
  if errorlevel 1 (
    echo [错误] 后端依赖同步失败。
    goto :fail
  )
)
popd

echo [2/3] 安装前端依赖并构建页面...
pushd "%~dp0web"
if not exist "node_modules\" (
  call pnpm install --frozen-lockfile --registry="%NPM_REGISTRY%"
  if errorlevel 1 (
    echo [提示] 国内镜像安装依赖失败，尝试默认源重试...
    call pnpm install --frozen-lockfile
    if errorlevel 1 (
      echo [错误] 前端依赖安装失败。
      goto :fail
    )
  )
)
call pnpm build
if errorlevel 1 (
  echo [错误] 前端构建失败。
  goto :fail
)
popd

echo [3/3] 启动 OCR 识别核算工作台...
pushd "%~dp0server"
uv run python -m app.launcher
if errorlevel 1 (
  echo [错误] 服务异常退出。
  goto :fail
)
popd
exit /b 0

:fail
popd >nul 2>nul
echo.
echo [错误] 启动失败，请查看上方提示。
pause
exit /b 1

:ensure_uv
set "UV_EXE="
for /f "delims=" %%i in ('where uv 2^>nul') do if not defined UV_EXE set "UV_EXE=%%i"
if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_EXE if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.cargo\bin\uv.exe"
if not defined UV_EXE if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UV_EXE=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"
if defined UV_EXE goto :uv_ready
echo [环境] 未检测到 uv，正在自动安装...
where winget >nul 2>nul
if not errorlevel 1 (
  echo [环境] 尝试通过 winget 安装 uv...
  winget install --id astral-sh.uv -e --source winget --accept-package-agreements --accept-source-agreements --disable-interactivity >nul 2>nul
)
if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_EXE if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.cargo\bin\uv.exe"
if not defined UV_EXE if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UV_EXE=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"
if not defined UV_EXE (
  for /f "delims=" %%i in ('where uv 2^>nul') do if not defined UV_EXE set "UV_EXE=%%i"
)
if defined UV_EXE goto :uv_ready
echo [环境] 尝试通过官方安装脚本安装 uv...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $ErrorActionPreference='Stop'; try { Invoke-RestMethod 'https://astral.sh/uv/install.ps1' | Invoke-Expression; exit 0 } catch { exit 1 }" >nul 2>nul
if not defined UV_EXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV_EXE if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV_EXE=%USERPROFILE%\.cargo\bin\uv.exe"
if not defined UV_EXE (
  for /f "delims=" %%i in ('where uv 2^>nul') do if not defined UV_EXE set "UV_EXE=%%i"
)
if not defined UV_EXE (
  echo [错误] uv 自动安装失败。请手动安装 uv 并确保 uv 在 PATH 中：https://docs.astral.sh/uv/
  exit /b 1
)
:uv_ready
for %%d in ("%UV_EXE%") do set "PATH=%%~dpd;%PATH%"
echo [环境] uv 已就绪。
exit /b 0

:ensure_node
set "NODE_MAJOR="
set "NODE_MINOR="
set "NODE_OK="
where node >nul 2>nul
if not errorlevel 1 (
  for /f "tokens=1,2 delims=v." %%a in ('node -v 2^>nul') do (
    set "NODE_MAJOR=%%a"
    set "NODE_MINOR=%%b"
  )
)
if not defined NODE_MAJOR goto :node_version_done
if %NODE_MAJOR% GEQ 23 set "NODE_OK=1"
if %NODE_MAJOR% EQU 22 if %NODE_MINOR% GEQ 12 set "NODE_OK=1"
if %NODE_MAJOR% EQU 20 if %NODE_MINOR% GEQ 19 set "NODE_OK=1"
:node_version_done
if defined NODE_OK (
  echo [环境] 已检测到 Node.js。
  exit /b 0
)
if exist "%NODE_HOME%\node.exe" (
  set "PATH=%NODE_HOME%;%PATH%"
  echo [环境] 已检测到本地便携版 Node.js。
  exit /b 0
)
echo [环境] 未检测到 Node.js，正在从国内镜像下载便携版...
if not exist "%TOOLS_DIR%" mkdir "%TOOLS_DIR%" >nul 2>nul
set "NODE_ARCHIVE=%TOOLS_DIR%\node-v%NODE_VERSION%-win-x64.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $urls=@('https://registry.npmmirror.com/-/binary/node/v%NODE_VERSION%/node-v%NODE_VERSION%-win-x64.zip','https://nodejs.org/dist/v%NODE_VERSION%/node-v%NODE_VERSION%-win-x64.zip'); $out='%NODE_ARCHIVE%'; foreach ($u in $urls) { try { Invoke-WebRequest -Uri $u -OutFile $out -UseBasicParsing; if ((Test-Path -LiteralPath $out) -and ((Get-Item -LiteralPath $out).Length -gt 1000000)) { exit 0 } } catch {} }; exit 1"
if errorlevel 1 (
  if exist "%NODE_ARCHIVE%" del /f /q "%NODE_ARCHIVE%" >nul 2>nul
  echo [错误] Node.js 下载失败。请检查网络后重试，或手动安装 Node.js 20.19+ / 22.12+。
  exit /b 1
)
echo [环境] 正在解压 Node.js...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Expand-Archive -LiteralPath '%NODE_ARCHIVE%' -DestinationPath '%TOOLS_DIR%' -Force -ErrorAction Stop; exit 0 } catch { exit 1 }"
if errorlevel 1 (
  if exist "%NODE_ARCHIVE%" del /f /q "%NODE_ARCHIVE%" >nul 2>nul
  echo [错误] Node.js 解压失败，请检查磁盘空间或重试。
  exit /b 1
)
del /f /q "%NODE_ARCHIVE%" >nul 2>nul
if not exist "%NODE_HOME%\node.exe" (
  echo [错误] Node.js 安装后未找到 node.exe，请删除 %TOOLS_DIR% 后重试。
  exit /b 1
)
set "PATH=%NODE_HOME%;%PATH%"
echo [环境] Node.js 便携版安装完成。
exit /b 0

:ensure_pnpm
where pnpm >nul 2>nul
if not errorlevel 1 (
  call pnpm -v >nul 2>nul
  if not errorlevel 1 (
    echo [环境] 已检测到 pnpm。
    exit /b 0
  )
)
set "PNPM_PREFIX=%TOOLS_DIR%\pnpm"
if exist "%PNPM_PREFIX%\pnpm.cmd" (
  set "PATH=%PNPM_PREFIX%;%PATH%"
  call pnpm -v >nul 2>nul
  if not errorlevel 1 (
    echo [环境] 已检测到本地便携版 pnpm。
    exit /b 0
  )
)
echo [环境] 未检测到 pnpm，正在通过国内镜像安装...
where npm >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 npm，无法安装 pnpm，请检查 Node.js 安装。
  exit /b 1
)
call npm install -g pnpm --prefix "%PNPM_PREFIX%" --registry="%NPM_REGISTRY%" >nul 2>nul
if errorlevel 1 (
  echo [提示] 国内镜像安装 pnpm 失败，尝试默认源重试...
  call npm install -g pnpm --prefix "%PNPM_PREFIX%"
  if errorlevel 1 (
    echo [错误] pnpm 安装失败，请检查网络后重试。
    exit /b 1
  )
)
if not exist "%PNPM_PREFIX%\pnpm.cmd" (
  echo [错误] pnpm 安装完成但未找到 pnpm.cmd。
  exit /b 1
)
set "PATH=%PNPM_PREFIX%;%PATH%"
echo [环境] pnpm 安装完成。
exit /b 0

:check_data_dir
if exist "%~dp0server\data\ocr.db" (
  echo [环境] 已检测到本地数据库 server\data\ocr.db。
) else (
  echo [提示] 未检测到 server\data\ocr.db，首次启动将自动创建空数据库。
)
exit /b 0
