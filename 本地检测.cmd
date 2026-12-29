@echo off
setlocal DisableDelayedExpansion
if "%~1"=="" (
    python -B "%~dp0scripts\aigc_detox_lcw_scan.py" detect --out-dir "%~dp0report"
) else (
    python -B "%~dp0scripts\aigc_detox_lcw_scan.py" detect "%~f1" --out-dir "%~dp0report"
)
if errorlevel 1 (
    pause
    exit /b 1
)
echo.
echo Finished. If you selected a file, open the generated HTML or PDF in the report folder.
pause
exit /b 0
