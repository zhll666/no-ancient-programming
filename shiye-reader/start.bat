@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PY="
where python >nul 2>nul && python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  where py >nul 2>nul && py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo.
  echo 未找到可用的 Python 3。请先安装 Python 3.10 或更新版本，再运行本脚本。
  echo.
  pause
  exit /b 1
)

%PY% app.py --open
set "EXITCODE=%ERRORLEVEL%"
echo.
echo 拾页已停止运行。按任意键关闭这个窗口。
echo 提示：想中断正在处理的书籍，请在网页的进度卡里点“中断任务”，不需要关闭控制台。
pause
endlocal & exit /b %EXITCODE%
