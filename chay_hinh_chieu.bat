@echo off
REM Phan mem rieng "Hinh chieu ghep". Dung .venv trong thu muc nay, khong co thi dung Python cua may.
cd /d %~dp0
if exist .venv\Scripts\pythonw.exe (
  start "" .venv\Scripts\pythonw.exe hinhchieu.py
) else (
  start "" pythonw.exe hinhchieu.py
)
