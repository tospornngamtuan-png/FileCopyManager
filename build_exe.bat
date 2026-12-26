@echo off
echo กำลังอัปเดต PyInstaller...
python -m pip install --upgrade pyinstaller

echo กำลังสร้างไฟล์ EXE พร้อมฝังไอคอน System Tray...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name FileCopyManagerTos --icon=ICON.ico --add-data "ICON.ico;." main.py

echo.
echo ========================================================
echo สร้าง EXE สำเร็จ! ไฟล์อยู่ที่: dist\FileCopyManagerTos.exe
echo ========================================================
pause