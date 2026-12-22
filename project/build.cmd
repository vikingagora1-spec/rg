@echo off
rem Windows x64, Python 3.10-3.14. Uses .\wheels if present (offline), otherwise PyPI.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv || goto :error
set PIPSRC=
if exist wheels set PIPSRC=--no-index --find-links wheels
.venv\Scripts\python.exe -m pip install -q %PIPSRC% -r requirements.txt || goto :error
.venv\Scripts\python.exe build.py %* || goto :error
pause
exit /b 0
:error
echo BUILD FAILED
pause
exit /b 1
