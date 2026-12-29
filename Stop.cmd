@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "APP_BIND_ADDRESS=127.0.0.1"
docker --context desktop-linux compose -f compose.yaml stop
if errorlevel 1 (
    echo Could not stop I Love Open Converter. Check Docker Desktop.
    popd
    if /i not "%~1"=="--no-pause" pause
    exit /b 1
)
popd
exit /b 0
