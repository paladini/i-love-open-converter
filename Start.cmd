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
if not exist ".env" (
    if exist "data\i-love-open-converter.sqlite3" (
        echo Existing installation detected. Keeping the full compatibility profile.
        copy /-y ".env.example" ".env" >nul
    ) else (
        echo New installation. Using Essentials without AI models or URL capture.
        copy /-y ".env.essentials" ".env" >nul
        if exist ".git" if exist "Dockerfile" (
            powershell -NoProfile -Command "$p='.env'; $s=[IO.File]::ReadAllText($p); if ($s -notmatch '(?m)^IMAGE_TAG=.+$') { exit 1 }; $s=[regex]::Replace($s,'(?m)^IMAGE_TAG=.+$','IMAGE_TAG=local-essentials'); [IO.File]::WriteAllText($p,$s)"
            if errorlevel 1 goto failed
        )
    )
)
if not exist ".env" goto failed
set "url_capture="
for /f "tokens=1,* delims==" %%A in ('%compose% config --environment ^| findstr /b /c:"ALLOW_URL_CAPTURE="') do if "%%A"=="ALLOW_URL_CAPTURE" if "%%B"=="1" set "url_capture=1"
if "%url_capture%"=="1" (
    if not exist "compose.url-access.yaml" (
        echo URL capture needs compose.url-access.yaml. Extract all release files.
        goto failed
    )
    echo URL capture is enabled. The web service can access public sites.
    set "compose=docker --context desktop-linux compose -f compose.yaml -f compose.url-access.yaml"
)
if not exist "data\" mkdir "data"
if not exist "data\" goto failed

set "local_image=ghcr.io/paladini/i-love-open-converter:local-essentials"
set "pull=missing"
%compose% config --images | findstr /l /c:"%local_image%" >nul
if not errorlevel 1 (
    if not exist "Dockerfile" (
        echo A local Essentials tag needs a source checkout with Dockerfile.
        goto failed
    )
    echo Building Essentials from this checkout. Docker reuses cached layers.
    docker --context desktop-linux build --build-arg PROFILE=essentials -t "%local_image%" .
    if errorlevel 1 goto failed
)
echo Waiting for the web app and worker. The first download can take several minutes.
%compose% up -d --pull %pull% --wait --wait-timeout 180
if errorlevel 1 (
    echo Check Docker Desktop, available disk space and APP_PORT in .env.
    echo This Compose file requires an image with gateway support.
    echo An IMAGE_TAG from 1.9.1 or earlier is incompatible. In a source checkout,
    echo set IMAGE_TAG=local-essentials to build the matching Essentials image.
    echo See README.md for upgrade and profile guidance.
    echo Run Stop.cmd to stop any services that started.
    goto failed
)

set "port="
for /f "tokens=1,2 delims=:" %%H in ('%compose% port gateway 8080') do if "%%H"=="127.0.0.1" set "port=%%I"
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
