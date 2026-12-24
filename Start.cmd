@echo off
setlocal
pushd "%~dp0" || exit /b 1
echo I Love Open Converter - local Windows startup
set "APP_BIND_ADDRESS=127.0.0.1"
set "compose=docker --context desktop-linux compose -f compose.yaml"

docker --context desktop-linux info >nul
if errorlevel 1 (
    echo Install or start Docker Desktop in Linux containers mode and try again.
    goto failed
)
if not exist ".env" copy /-y ".env.example" ".env" >nul
if not exist ".env" goto failed
if not exist "data\" mkdir "data"
if not exist "data\" goto failed

echo Waiting for the web app and worker. The first download can take several minutes.
%compose% up -d --wait --wait-timeout 180
if errorlevel 1 (
    echo Check Docker Desktop, available disk space and APP_PORT in .env.
    echo Run Stop.cmd to stop any services that started.
    goto failed
)

set "port="
for /f "tokens=1,2 delims=:" %%H in ('%compose% port web 8080') do if "%%H"=="127.0.0.1" set "port=%%I"
if not defined port (
    echo Cannot confirm a local URL. Check Docker Desktop before opening the app.
    goto failed
)
echo Ready at http://127.0.0.1:%port%/
if /i not "%~1"=="--no-browser" start "" "http://127.0.0.1:%port%/"
popd
exit /b 0

:failed
popd
if /i not "%~1"=="--no-browser" pause
exit /b 1
