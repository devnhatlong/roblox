@echo off
rem Build app into one exe file: dist\RobloxAutoCreator.exe
cd /d "%~dp0"
python -m pip install -q pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name RobloxAutoCreator ^
  --collect-all winrt --collect-data qtawesome ^
  --hidden-import winocr --hidden-import pyautogui --exclude-module cv2 ^
  --distpath dist --workpath build app.py
echo.
echo Done: dist\RobloxAutoCreator.exe
pause
