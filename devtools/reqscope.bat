@echo off
rem Mở ReqScope: tự mở lại Roblox kèm cổng debug rồi bật bảng theo dõi request ở trình duyệt.
rem LƯU Ý: bật cổng debug sẽ làm rớt check human khi tạo tài khoản — chỉ dùng để soi request.
rem Chạy từ thư mục gốc project (cha của devtools) để import ocr_click.
cd /d "%~dp0\.."
set "TEMP=D:\Temp\Codex"
set "TMP=D:\Temp\Codex"
set "PLAYWRIGHT_BROWSERS_PATH=D:\Temp\Codex\ms-playwright"
D:\Python312\python.exe devtools\reqscope.py --launch
