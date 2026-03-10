@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

:query_prompt
set /p "LEAD_QUERY=Enter the type of business to search for (e.g. gyms, restaurants): "
if "%LEAD_QUERY%"=="" (
    echo Please enter a non-empty search term.
    goto query_prompt
)

set /p "LOCATION_TAB=Enter the worksheet name for locations (leave blank for default): "

if "%LOCATION_TAB%"=="" (
    set "LOC_ARG="
) else (
    set "LOC_ARG=--zips \"%LOCATION_TAB%\""
)

echo.
echo Running lead collector for "%LEAD_QUERY%"...
python -m src.main --verbose --query "%LEAD_QUERY%" %LOC_ARG%
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo Lead collection failed with exit code %EXIT_CODE%.
)

exit /b %EXIT_CODE%