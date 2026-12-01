@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

set "PY=C:\Users\BJ\AppData\Local\Programs\Python\Python314\python.exe"

echo [1/3] Установка зависимостей...
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt
"%PY%" -m pip install pyinstaller
if errorlevel 1 goto :error

echo [2/3] Сборка...
"%PY%" -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name ScreenShotTool ^
  --hidden-import pystray._win32 ^
  main.py
if errorlevel 1 goto :error

echo [3/3] Готово. Файл: dist\ScreenShotTool.exe
pause
goto :eof

:error
echo.
echo Сборка завершилась с ошибкой. Нажмите любую клавишу.
pause
