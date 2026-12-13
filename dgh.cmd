@echo off
rem dgh launcher for Windows cmd (jumpbox / CloudPC). Uses .venv if present, else py -3, else python.
setlocal
set "DGH_ROOT=%~dp0"
set "PYTHONPATH=%DGH_ROOT%;%PYTHONPATH%"
set "DGH_PY=python"
where py >nul 2>nul
if not errorlevel 1 set "DGH_PY=py -3"
if exist "%DGH_ROOT%.venv\Scripts\python.exe" set "DGH_PY="%DGH_ROOT%.venv\Scripts\python.exe""
%DGH_PY% -m docgenhandler %*
exit /b %ERRORLEVEL%
