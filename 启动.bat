@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if exist "%~dp0bin\piper\espeak-ng-data\phontab" set "ESPEAK_DATA_PATH=%~dp0bin\piper\espeak-ng-data"
echo ============================================
echo   门店宣传片 - 正在启动，请稍等...
echo   启动后浏览器会自动打开本机页面。
echo   手机演示：手机和电脑连同一个 Wi-Fi，
echo   打开窗口里显示的「手机打开」地址即可。
echo   手机录音：用窗口里显示的 https「手机录音」地址打开，
echo   第一次提示“连接不是私密连接”时点「高级→继续前往」。
echo   关闭本窗口即停止服务。
echo ============================================
start /min cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8765"
python\python.exe web\app.py
pause
