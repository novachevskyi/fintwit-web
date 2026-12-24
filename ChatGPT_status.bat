@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if "%~1"=="" (
  ".venv\Scripts\python.exe" -m app.chatgpt_plan status
) else (
  ".venv\Scripts\python.exe" -m app.chatgpt_plan %*
)
if errorlevel 1 echo An error occurred. See the message above.
if not defined SENTIMENT_NO_PAUSE pause
