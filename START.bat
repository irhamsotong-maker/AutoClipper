@echo off
setlocal
cd /d "%~dp0"

rem --- Pasang update START.bat yang tertunda (harus baris pertama, satu baris) ---
if exist "START.bat.new" move /y "START.bat.new" "START.bat" >nul & start "" "%~dp0START.bat" & exit /b

title AutoClipper
echo ============================================
echo   AutoClipper - clipper video gratis
echo ============================================

rem --- Cari Python 3.10 - 3.12 ---
set "PY="
for %%V in (3.12 3.11 3.10) do (
  if not defined PY (
    py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; exit(0 if (3,10)<=sys.version_info[:2]<=(3,12) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  if exist ".venv\Scripts\python.exe" goto :havevenv
  echo Python 3.12 belum terpasang. Memasang lewat winget...
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  if errorlevel 1 (
    echo.
    echo Gagal memasang Python otomatis. Silakan pasang Python 3.12 dari
    echo https://www.python.org/downloads/  ^(centang "Add python.exe to PATH"^)
    echo lalu jalankan START.bat lagi.
    pause
    exit /b 1
  )
  set "PY=py -3.12"
)

rem --- Buat lingkungan virtual (sekali saja) ---
if not exist ".venv\Scripts\python.exe" (
  echo Membuat lingkungan Python...
  %PY% -m venv .venv
  if errorlevel 1 ( echo Gagal membuat venv. & pause & exit /b 1 )
)

:havevenv
set "VPY=.venv\Scripts\python.exe"

if not exist ".venv\.installed" (
  echo Memasang komponen ^(hanya pertama kali, beberapa menit^)...
  "%VPY%" -m pip install --upgrade pip
  "%VPY%" -m pip install -r requirements.txt
  if errorlevel 1 ( echo Gagal memasang komponen. Cek koneksi internet. & pause & exit /b 1 )
  where nvidia-smi >nul 2>&1
  if not errorlevel 1 (
    echo GPU NVIDIA terdeteksi - memasang library CUDA untuk transkripsi cepat...
    "%VPY%" -m pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
  )
  echo ok> ".venv\.installed"
)

rem --- Node.js untuk template animasi HyperFrames (sekali saja) ---
if not exist ".venv\.node" (
  where node >nul 2>&1
  if errorlevel 1 (
    if not exist "%ProgramFiles%\nodejs\node.exe" (
      echo Memasang Node.js untuk template animasi ^(sekali saja^)...
      winget install -e --id OpenJS.NodeJS.LTS --accept-source-agreements --accept-package-agreements
    )
  )
  echo ok> ".venv\.node"
)

rem --- Buat shortcut di Desktop (sekali saja) ---
if not exist ".venv\.shortcut" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$d=[Environment]::GetFolderPath('Desktop'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'AutoClipper.lnk')); $s.TargetPath='%~dp0START.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%SystemRoot%\System32\imageres.dll,18'; $s.Save()" >nul 2>&1
  if not errorlevel 1 (
    echo Shortcut "AutoClipper" dibuat di Desktop.
    echo ok> ".venv\.shortcut"
  )
)

rem --- Cek update aplikasi dari GitHub ---
"%VPY%" updater.py
if exist "START.bat.new" (
  echo Launcher ikut diperbarui, membuka ulang...
  move /y "START.bat.new" "START.bat" >nul & start "" "%~dp0START.bat" & exit /b
)

rem --- yt-dlp sering perlu update supaya download YouTube tetap jalan ---
"%VPY%" -m pip install -q -U yt-dlp >nul 2>&1

echo.
echo Membuka AutoClipper di browser... ^(jangan tutup jendela ini^)
"%VPY%" clipper.py
pause
