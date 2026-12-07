@echo off
chcp 65001 >nul
cd /d "%~dp0"
set REPO=aaaaaiagent
echo 正在从 GitHub 拉最新代码...
powershell -NoProfile -Command "Invoke-WebRequest -Uri https://codeload.github.com/dragondu777777/%REPO%/zip/refs/heads/main -OutFile update.zip; Expand-Archive -Force update.zip update_tmp; Copy-Item -Recurse -Force update_tmp\%REPO%-main\* .; Remove-Item -Recurse -Force update_tmp, update.zip"
echo 更新完成，代码和启动、自检脚本都已更新，重新双击启动.bat 即可。
pause
