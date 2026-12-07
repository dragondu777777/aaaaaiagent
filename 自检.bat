@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if exist "%~dp0bin\piper\espeak-ng-data\phontab" set "ESPEAK_DATA_PATH=%~dp0bin\piper\espeak-ng-data"
del 自检日志.txt 2>nul
rmdir /s /q .work-check 2>nul
mkdir .work-check
call :say ============================================
call :say   门店宣传片 - 自检
call :say   依次检查：文件、Edge 在线配音、Piper 三个音色、完整生成
call :say ============================================
call :say.
call :say -- 1. 文件检查 --
if not exist python\python.exe call :say [缺文件] python\python.exe
if not exist bin\ffmpeg.exe call :say [缺文件] bin\ffmpeg.exe
if not exist bin\ffprobe.exe call :say [缺文件] bin\ffprobe.exe
if not exist bin\piper\piper.exe call :say [缺文件] bin\piper\piper.exe
if not exist bin\piper\espeak-ng-data\phontab call :say [缺文件] bin\piper\espeak-ng-data，华燕音色需要它
if not exist models\zh_CN-huayan-medium.onnx call :say [缺文件] models\zh_CN-huayan-medium.onnx
if not exist models\zh_CN-chaowen-medium.onnx call :say [缺文件] models\zh_CN-chaowen-medium.onnx
if not exist models\zh_CN-xiao_ya-medium.onnx call :say [缺文件] models\zh_CN-xiao_ya-medium.onnx
if not exist g2pW\g2pw.onnx call :say [缺文件] g2pW\g2pw.onnx
call :say [文件检查] 完成，上面没出现 [缺文件] 就是齐的
call :say.
call :say -- 2. Edge 在线配音，需联网，失败不致命 --
python\python.exe -u make_promo.py --shop 自检 --need 试听 --images demo --preview-voice zh-CN-XiaoxiaoNeural --preview-out .work-check\preview-edge.mp3 >> 自检日志.txt 2>&1
if exist .work-check\preview-edge.mp3 (call :say [通过] Edge 配音) else (call :say [失败] Edge 配音，原因见自检日志.txt 末尾)
call :say.
call :say -- 3. Piper 离线音色 --
for %%V in (huayan xiao_ya chaowen) do call :test_piper %%V
call :say.
call :say -- 4. 完整生成，华燕音色 --
python\python.exe -u make_promo.py --shop 自检理发店 --industry 理发 --need 新店开业剪发15元老师傅手艺好 --price 剪发15元 --voice huayan --bgm light --images demo --out check.mp4 --workdir .work-check >> 自检日志.txt 2>&1
if not exist check.mp4 call :say [失败] 未生成 check.mp4，原因见自检日志.txt 末尾
if not exist check.mp4 goto :end
bin\ffprobe.exe -v error -show_entries stream=codec_type -of csv=p=0 check.mp4 > .work-check\streams.txt 2>nul
findstr /x "audio" .work-check\streams.txt >nul && call :say [通过] 已生成 check.mp4，且含音频轨 || call :say [失败] check.mp4 没有音频轨
:end
call :say.
call :say [自检结束] 详细日志见 自检日志.txt
echo.
type 自检日志.txt
pause
goto :eof

:test_piper
python\python.exe -u make_promo.py --shop 自检 --need 试听 --images demo --preview-voice %1 --preview-out .work-check\preview-%1.mp3 >> 自检日志.txt 2>&1
if exist .work-check\preview-%1.mp3 (call :say [通过] Piper %1) else (call :say [失败] Piper %1，原因见自检日志.txt 末尾)
goto :eof

:say
echo %*
echo %*>> 自检日志.txt
goto :eof
