@echo off
REM Chạy phần mềm từ mã nguồn (cần cài Python 3.12+ từ python.org, tick "Add to PATH")
cd /d %~dp0
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r requirements.txt
)
.venv\Scripts\python run.py %*
