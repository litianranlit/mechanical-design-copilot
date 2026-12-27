@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Missing .venv. See README.md or run py -3.12 -m venv .venv 1>&2
    set "code=2"
    goto finish
)
".venv\Scripts\python.exe" -E -s -X utf8 launcher.py %*
set "code=%errorlevel%"
:finish
popd
if not "%code%"=="0" if "%~1"=="" pause
exit /b %code%
