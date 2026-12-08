@echo off
cd /d "%~dp0"
python -m venv --without-pip --system-site-packages .venv
python -m pip --python .venv\Scripts\python.exe install -r requirements.txt
if errorlevel 1 (
  echo Installation failed. Check the message above.
  pause
  exit /b 1
)
echo Setup complete. Run Start Studio.cmd.
pause
