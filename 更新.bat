@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem ===== 仓库名确定后把下面一行改成你的仓库名 =====
set REPO=aaaaaiagent
echo 正在从 GitHub 拉最新代码...
powershell -NoProfile -Command "Invoke-WebRequest -Uri https://codeload.github.com/dragondu777777/%REPO%/zip/refs/heads/main -OutFile update.zip; Expand-Archive -Force update.zip update_tmp; Copy-Item -Recurse -Force update_tmp\%REPO%-main\* .; Remove-Item -Recurse -Force update_tmp, update.zip"
echo 更新完成，重新双击启动.bat 即可。
pause
