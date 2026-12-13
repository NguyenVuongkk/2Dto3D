@echo off
REM Ban thu Jig2D3D co chuc nang hinh chieu dung (chua ghep nhanh chinh).
cd /d %~dp0
if exist .venv\Scripts\pythonw.exe (
  start "" .venv\Scripts\pythonw.exe run.py %*
) else (
  start "" pythonw.exe run.py %*
)
