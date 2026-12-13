@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [Loi] Khong tim thay .venv\Scripts\python.exe
    exit /b 1
)

echo [1/4] Kiem tra PyInstaller...
"%PYTHON_EXE%" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    "%PYTHON_EXE%" -m pip install pyinstaller || exit /b 1
)

echo [2/4] Tao icon ung dung...
"%PYTHON_EXE%" -c "from pathlib import Path; from PySide6.QtWidgets import QApplication; from app.ui.tray import create_app_icon; app = QApplication([]); Path('assets').mkdir(exist_ok=True); create_app_icon().pixmap(64, 64).save('assets/app.ico', 'ICO')" || exit /b 1

echo [3/4] Dong goi ban portable bang PyInstaller...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean ScreenshotAI.spec || exit /b 1

echo [4/4] Tao goi ZIP portable, goi cap nhat nhanh va manifest SHA-256...
"%PYTHON_EXE%" scripts\package_release.py --dist-dir dist\ScreenshotAI --output-dir dist || exit /b 1

echo.
echo Hoan tat! Da tao:
echo   - dist\ScreenshotAI-Portable.zip (ban day du cho may moi)
echo   - dist\app-core.zip (goi cap nhat nhanh chi chua phan thay doi)
echo   - dist\update-manifest.json (bang SHA-256 doi chieu)
