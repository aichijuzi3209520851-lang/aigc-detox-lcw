@echo off
setlocal DisableDelayedExpansion
set "LCW_PYTHON=python"
if exist "%~dp0.venv\Scripts\python.exe" set "LCW_PYTHON=%~dp0.venv\Scripts\python.exe"
if "%~1"=="" (
    "%LCW_PYTHON%" -B "%~dp0scripts\aigc_detox_lcw_scan.py" detect --out-dir "%~dp0report"
) else (
    "%LCW_PYTHON%" -B "%~dp0scripts\aigc_detox_lcw_scan.py" detect "%~f1" --out-dir "%~dp0report"
)
set "LCW_EXIT=%ERRORLEVEL%"
if not "%LCW_EXIT%"=="0" (
    pause
    exit /b %LCW_EXIT%
)
echo.
echo Finished. If you selected a file, open the generated HTML or PDF in the report folder.
pause
exit /b 0
