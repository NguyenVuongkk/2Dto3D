@echo off
REM Cai OpenFOAM (mien phi) de chay CFD trong cua so "Han song". Can mang, chi lam 1 lan.
REM wsl tra ma loi AM (-1): "if errorlevel 1" khong bat duoc, phai dung "||" / so sanh khac 0.
chcp 65001 >nul
set "WSL_UTF8=1"
wsl --status >nul 2>&1 || goto cai_wsl
wsl -d Ubuntu-24.04 -u root -- true >nul 2>&1 && goto cai_foam
echo Dang tai Ubuntu 24.04...
wsl --install -d Ubuntu-24.04 --no-launch
wsl -d Ubuntu-24.04 -u root -- true >nul 2>&1 && goto cai_foam
ubuntu2404.exe install --root
wsl -d Ubuntu-24.04 -u root -- true || goto loi

:cai_foam
echo Dang cai OpenFOAM...
wsl -d Ubuntu-24.04 -u root -- bash -c "apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y openfoam"
wsl -d Ubuntu-24.04 -u root -- which interFoam || goto loi
echo.
echo DA CAI XONG. Mo phan mem, bam nut Han song.
pause
exit /b 0

:cai_wsl
echo May chua co WSL. Dang cai WSL, Windows se hoi quyen quan tri...
powershell -NoProfile -Command "Start-Process wsl -ArgumentList '--install','--no-distribution' -Verb RunAs -Wait"
echo.
echo Hay KHOI DONG LAI MAY roi chay lai file nay.
pause
exit /b 0

:loi
echo.
echo CHUA CAI DUOC OpenFOAM. Chup man hinh nay gui lai de kiem tra.
pause
exit /b 1
