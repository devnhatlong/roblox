@echo off
rem Build app into one exe file: dist\RobloxAutoCreator.exe
cd /d "%~dp0"
set "TEMP=D:\Temp\Codex"
set "TMP=D:\Temp\Codex"
set "PYINSTALLER_CONFIG_DIR=D:\Temp\Codex\pyinstaller"
set "PYTHONPYCACHEPREFIX=D:\Temp\Codex\pycache"
set "PLAYWRIGHT_BROWSERS_PATH=D:\Temp\Codex\ms-playwright"
D:\Python312\python.exe -m PyInstaller --noconfirm --onefile --windowed --name RobloxAutoCreator ^
  --collect-all winrt --collect-data qtawesome --collect-all playwright ^
  --hidden-import winocr --hidden-import pyautogui --hidden-import cookie_flow --exclude-module cv2 ^
  --add-data "D:\Temp\Codex\ms-playwright;ms-playwright" ^
  --distpath dist --workpath build app.py
if errorlevel 1 exit /b 1
echo Done: dist\RobloxAutoCreator.exe
