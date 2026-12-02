@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo 检查依赖目录 ...
if not exist "vendor\selenium" (
  echo [错误] 找不到 vendor\selenium
  echo 先从 wjx-zemelee\pylibs 复制 selenium 及其依赖到本目录的 vendor 里。
  pause
  exit /b 1
)
if not exist "..\drivers\chromedriver-win64\chromedriver.exe" (
  echo [错误] 找不到 ..\drivers\chromedriver-win64\chromedriver.exe
  pause
  exit /b 1
)

echo 正在打包 WjxQuota.exe ...
python -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name WjxQuota ^
  --paths "vendor" ^
  --collect-submodules selenium ^
  --collect-submodules trio ^
  --collect-submodules trio_websocket ^
  --collect-submodules wsproto ^
  --add-data "web;web" ^
  --add-data "schema.json;." ^
  --add-data "..\drivers;drivers" ^
  app.py

if errorlevel 1 (
  echo.
  echo 打包失败，看上面的报错。
  pause
  exit /b 1
)

echo.
echo 打包完成：%~dp0dist\WjxQuota.exe
pause
