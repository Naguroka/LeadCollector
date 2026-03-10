@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

if "%1"=="--verbose" (
    set "BOT_FLAGS=--verbose"
) else (
    set "BOT_FLAGS="
)

echo Starting Discord lead bot...
python -m src.discord_bot %BOT_FLAGS%
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo Discord bot exited with code %EXIT_CODE%.
)

pause
exit /b %EXIT_CODE%