@echo off
setlocal

echo ==========================================
echo   File Copy Manager V3 - Build EXE
echo ==========================================
echo.

python -m pip install --upgrade Pillow pyinstaller

if exist ICON.ico (
    echo [1/2] พบ ICON.ico - ใช้เป็นไอคอน EXE
    python -m PyInstaller --noconfirm --clean --onefile --windowed ^
      --name FileCopyManagerV3 --icon ICON.ico ^
      --add-data "bg.jpeg;." main.py
) else (
    echo [1/2] ไม่พบ ICON.ico - สร้าง EXE โดยไม่มีไอคอน
    python -m PyInstaller --noconfirm --clean --onefile --windowed ^
      --name FileCopyManagerV3 ^
      --add-data "bg.jpeg;." main.py
)

echo.
echo [2/2] เสร็จแล้ว
echo EXE: dist\FileCopyManagerV3.exe
echo.
pause
