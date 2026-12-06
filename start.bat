@echo off
REM Agent Relay console: one-click start (Windows). Needs Python 3.11+ and Node.js 20.19+.
setlocal
cd /d "%~dp0"
set "PY=py"
set "PYARGS=-3"
where py >nul 2>nul
if errorlevel 1 set "PY=python"
if errorlevel 1 set "PYARGS="
where node >nul 2>nul
if errorlevel 1 goto nonode
if exist "relay_app\node_modules\chrome-devtools-mcp" goto run
echo Installing the pinned Chrome DevTools MCP server once...
pushd relay_app
call npm ci --no-audit --no-fund
popd
:run
%PY% %PYARGS% -m relay_app
if errorlevel 1 pause
exit /b %ERRORLEVEL%
:nonode
echo Node.js 20.19 or newer is required: https://nodejs.org
pause
exit /b 1
