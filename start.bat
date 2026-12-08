@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "OUT_DIR=%~1"
if "%OUT_DIR%"=="" set "OUT_DIR=%~dp0output"
if "%COMFY_URL%"=="" set "COMFY_URL=http://127.0.0.1:8188"
if "%WEB_PORT%"=="" set "WEB_PORT=8765"

echo.
echo ==========================================
echo   ComfyUI 批量抽卡 · 一键启动
echo ==========================================
echo.

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] 未找到 Python 3.10+，请先安装 Python 并加入 PATH。
    pause
    exit /b 1
)

python "%~dp0scripts\preflight_start.py" --comfy-url "%COMFY_URL%" --port %WEB_PORT% --out "%OUT_DIR%" --db "%~dp0data\jobs.sqlite3" --upload-dir "%~dp0uploads"
set "CHECK=%ERRORLEVEL%"

if "%CHECK%"=="2" (
    echo [INFO] 已有服务在运行，直接打开页面。
    start "" "http://127.0.0.1:%WEB_PORT%/"
    exit /b 0
)

if not "%CHECK%"=="0" (
    echo.
    echo [ERROR] 启动前检查未通过，请按上面的提示处理后重试。
    pause
    exit /b 1
)

start "ComfyUI Batch Web" cmd /k python -u -m comfy_batch web --host 127.0.0.1 --port %WEB_PORT% --server "%COMFY_URL%" --out "%OUT_DIR%" --db "%~dp0data\jobs.sqlite3" --upload-dir "%~dp0uploads"
ping -n 4 127.0.0.1 >nul
start "" "http://127.0.0.1:%WEB_PORT%/"

echo.
echo [OK] 服务已在新窗口启动，浏览器即将打开。
echo      Close that window to stop the service.
exit /b 0
