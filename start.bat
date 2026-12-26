@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" run.py
    exit /b 0
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" run.py
    exit /b %errorlevel%
)

echo [MCServer Studio] 가상환경(.venv)을 생성하고 패키지를 설치합니다...
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
start "" ".venv\Scripts\pythonw.exe" run.py
