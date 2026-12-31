@echo off
REM Chạy phần mềm từ mã nguồn (cần cài Python 3.12+ từ python.org, tick "Add to PATH")
cd /d %~dp0
if not exist .venv (
  python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\pip install -r requirements.txt
)
REM tu_cap_nhat.py kéo bản sửa mới từ GitHub, có thể thay cả file .bat này: mọi lệnh sau nó phải nằm trong
REM cùng khối ngoặc (cmd đã đọc sẵn cả khối) và kết thúc bằng exit /b.
if /i "%~1"=="--debug" (
  REM Chế độ gỡ lỗi: giữ bảng đen để xem thông báo
  .venv\Scripts\python tu_cap_nhat.py
  .venv\Scripts\python run.py %2 %3 %4
  exit /b
) else (
  REM Chạy không hiện bảng đen
  .venv\Scripts\python tu_cap_nhat.py
  start "" .venv\Scripts\pythonw.exe run.py %*
  exit /b
)
