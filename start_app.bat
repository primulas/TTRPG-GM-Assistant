@echo off
title "TTRPG GM Assistant"
cd /d "%~dp0"

echo ===================================================
echo              TTRPG GM Assistant
echo ===================================================
echo.

:: 0. Check for stable updates (if git is available and repo is cloned)
set "DID_GIT_UPDATE=0"
if exist "%~dp0.git" (
    where git >nul 2>&1
    if not errorlevel 1 (
        echo [UPDATE] Checking for updates from repository...
        powershell -NoProfile -Command "$pre = (git rev-parse --short HEAD 2>$null); $pullOut = (git pull --ff-only 2>&1 | ForEach-Object { $_.ToString() } | Out-String).Trim(); $pullExit = $LASTEXITCODE; $post = (git rev-parse --short HEAD 2>$null); if ($pullExit -ne 0) { Write-Host '[UPDATE] Warning: Could not auto-update from repository (offline, Git auth expired, or local edits). Continuing with current version.'; if ($pullOut) { Write-Host $pullOut }; exit 0 }; if ($pre -and $post -and ($pre -ne $post)) { Write-Host '[UPDATE] Client updated from' $pre 'to' $post '!'; $state = @{ previous_commit = $pre; current_commit = $post; updated_at = (Get-Date).ToUniversalTime().ToString('o') } | ConvertTo-Json -Compress; New-Item -ItemType Directory -Force -Path 'backend\data' | Out-Null; Set-Content -Path 'backend\data\.last_update_state.json' -Value $state -Encoding UTF8; exit 10 } else { exit 0 }"
        if errorlevel 10 set "DID_GIT_UPDATE=1"
    )
)

:: 0b. If bundled portable Python exists alongside launcher, boot directly in portable mode
if exist "%~dp0python\python.exe" (
    set "GM_ASSISTANT_PORTABLE=1"
    set "GM_ASSISTANT_OPEN_BROWSER=1"
    cd /d "%~dp0backend"
    echo Starting TTRPG GM Assistant ^(portable runtime^)...
    echo.
    "%~dp0python\python.exe" app.py
    exit /b %errorlevel%
)

:: 1. Check for Python installation (check 'python' first, fallback to 'py' launcher)
set "PYTHON_CMD="
python --version >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=python"
) else (
    py --version >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_CMD=py"
    )
)

if not defined PYTHON_CMD (
    echo [ERROR] Python was not found in your system PATH.
    echo Please install Python 3.10, 3.11, or 3.12 from https://www.python.org/downloads/
    echo Be sure to check the box: "Add Python to PATH" during installation.
    echo.
    pause
    exit /b 1
)

:: 2. Setup Virtual Environment on first run
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [SETUP] First-time setup detected.
    echo Creating isolated Python virtual environment .venv...
    %PYTHON_CMD% -m venv "%~dp0.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        echo Please ensure you have Python 3.10, 3.11, or 3.12 installed.
        echo.
        pause
        exit /b 1
    )
    echo Installing base application dependencies...
    "%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
    "%~dp0.venv\Scripts\pip.exe" install -r "%~dp0backend\requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install application dependencies.
        echo If you are running an experimental or pre-release Python version,
        echo please install Python 3.11 or 3.12 from https://www.python.org/downloads/
        echo.
        pause
        exit /b 1
    )
    powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 '%~dp0backend\requirements.txt').Hash" > "%~dp0.venv\.req_hash"
    echo [SETUP] Core environment successfully configured!
    echo.
) else (
    if "%DID_GIT_UPDATE%"=="1" (
        if exist "%~dp0.venv\Scripts\pip.exe" (
            powershell -NoProfile -Command "$cur=(Get-FileHash -Algorithm SHA256 '%~dp0backend\requirements.txt').Hash; $prev=if(Test-Path '%~dp0.venv\.req_hash'){(Get-Content '%~dp0.venv\.req_hash' -Raw).Trim()}else{''}; if($cur -ne $prev){exit 1}else{exit 0}"
            if errorlevel 1 (
                echo [UPDATE] requirements.txt changed; syncing dependencies...
                "%~dp0.venv\Scripts\pip.exe" install -r "%~dp0backend\requirements.txt" --quiet
                if not errorlevel 1 (
                    powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 '%~dp0backend\requirements.txt').Hash" > "%~dp0.venv\.req_hash"
                )
            )
        )
    )
)

:: 3. Check if Port 8000 is already in use
echo Checking if port 8000 is already in use...
powershell -NoProfile -Command "$conn = Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue; if ($conn) { Write-Host 'Port 8000 is already in use by PID ' $conn.OwningProcess '. Opening browser...'; exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo.
    echo An instance is already running on port 8000.
    start http://localhost:8000
    timeout /t 3 >nul
    exit /b 0
)

:: 4. Start Backend Server
cd /d "%~dp0backend"
set "GM_ASSISTANT_OPEN_BROWSER=1"
echo Starting TTRPG GM Assistant...
echo.
echo (Keep this window open while using the app. Press Ctrl+C or close this window to stop.)

"%~dp0.venv\Scripts\python.exe" app.py
