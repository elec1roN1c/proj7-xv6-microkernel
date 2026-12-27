@echo off
setlocal
chcp 65001 >nul
python -B -X utf8 "%~dp0repack.py"
if errorlevel 1 goto packerror
echo 正在本机断网核验工程和验收记录，预计需要几分钟。
wsl.exe --distribution Ubuntu-24.04 --cd "%~dp0proj7" --exec bash ../render/verify.sh
if errorlevel 1 goto checkerror
echo 新包和本机复核均已完成。请自行确认视频链接与队员说明。未上传、未提交。
pause
exit /b 0
:packerror
echo 请检查上面的提示。未运行交付复核。
pause
exit /b 1
:checkerror
echo 已生成新包，本机交付复核尚未通过。请检查 Docker 和同目录日志。
pause
exit /b 2
