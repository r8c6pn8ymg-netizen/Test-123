@echo off
rem Atlas Terminal - Start fuer Windows (Doppelklick).
rem Legt beim ersten Mal eine virtuelle Umgebung (.venv) an, installiert die
rem Abhaengigkeiten, startet die App und oeffnet http://localhost:8000 im Browser.
setlocal EnableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul

set "PY="
where py >nul 2>nul && (py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=py -3")
if not defined PY (
  where python >nul 2>nul && (python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PY=python")
)
if not defined PY (
  echo FEHLER: Python 3.10 oder neuer wurde nicht gefunden.
  echo Bitte von https://www.python.org installieren ^(Haken bei "Add python.exe to PATH" setzen^).
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [Atlas] Lege virtuelle Umgebung an ...
  %PY% -m venv .venv || goto :fail
)
set "VPY=.venv\Scripts\python.exe"

set "WANT="
for /f "usebackq delims=" %%h in (`type requirements.txt requirements-torch.txt 2^>nul ^| "%VPY%" -c "import sys,hashlib;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())"`) do set "WANT=%%h"
set "HAVE="
if exist ".venv\.atlas-installed" set /p HAVE=<".venv\.atlas-installed"
if not "!HAVE!"=="!WANT!" (
  echo [Atlas] Installiere Abhaengigkeiten ^(einmalig, einige Minuten^) ...
  "%VPY%" -m pip install --upgrade pip >nul
  "%VPY%" -m pip install -r requirements-torch.txt --index-url https://download.pytorch.org/whl/cpu || goto :fail
  "%VPY%" -m pip install -r requirements.txt || goto :fail
  > ".venv\.atlas-installed" echo !WANT!
)

echo [Atlas] Starte Atlas Terminal auf http://localhost:8000 ^(Fenster schliessen zum Beenden^) ...
"%VPY%" run.py %*
pause
exit /b 0

:fail
echo FEHLER bei der Installation. Details siehe oben.
pause
exit /b 1