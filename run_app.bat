@echo off
cd /d "%~dp0"
set "TEMP=D:\Temp\Codex"
set "TMP=D:\Temp\Codex"
set "PLAYWRIGHT_BROWSERS_PATH=D:\Temp\Codex\ms-playwright"
start "" D:\Python312\pythonw.exe app.py
