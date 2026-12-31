# Opt-in Windows integration test using Docker Desktop. Build local-essentials first for development checkouts.
param([switch]$ExistingInstall)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$project = 'iloc-test-' + [guid]::NewGuid().ToString('N')
$folder = Join-Path $env:TEMP "$project with spaces"
New-Item -ItemType Directory -Path $folder | Out-Null
foreach ($file in 'Start.cmd', 'Stop.cmd', 'compose.yaml', '.env.example', '.env.essentials') {
    Copy-Item (Join-Path $root $file) $folder
}
New-Item -ItemType Directory -Path (Join-Path $folder 'docker') | Out-Null
Copy-Item (Join-Path $root 'docker/local-gateway.conf') (Join-Path $folder 'docker')
$previous = $env:COMPOSE_PROJECT_NAME, $env:IMAGE_TAG, $env:APP_PORT, $env:APP_BIND_ADDRESS
$env:COMPOSE_PROJECT_NAME = $project
$env:IMAGE_TAG = 'ci-gateway-current'
$template = '.env.essentials'
if ($ExistingInstall) {
    New-Item -ItemType Directory -Path "$folder\data" | Out-Null
    New-Item -ItemType File -Path "$folder\data\i-love-open-converter.sqlite3" | Out-Null
    $template = '.env.example'
    # Check the legacy template without downloading the full profile for this smoke test.
    $env:IMAGE_TAG = ((Get-Content "$folder\.env.example" | Where-Object { $_ -match '^IMAGE_TAG=' }) -split '=')[1] + '-pdf'
}
$env:APP_PORT = '18083'
$env:APP_BIND_ADDRESS = '0.0.0.0'
try {
    & "$folder\Start.cmd" --no-browser
    if ($LASTEXITCODE -ne 0) { throw 'First launch failed' }
    if ((Get-Content "$folder\.env" -Raw) -ne (Get-Content "$folder\$template" -Raw)) {
        throw 'Unexpected defaults'
    }
    Add-Content "$folder\.env" '# preserve this customization'
    Set-Content "$folder\data\example.txt" 'keep'
    & "$folder\Start.cmd" --no-browser
    if ($LASTEXITCODE -ne 0) { throw 'Restart failed' }
    $endpoint = docker --context desktop-linux compose -f "$folder\compose.yaml" port gateway 8080
    if ($endpoint -ne '127.0.0.1:18083') { throw "Unexpected endpoint $endpoint" }
    Invoke-RestMethod "http://$endpoint/healthz"
    & "$folder\Stop.cmd" --no-pause
    if ($LASTEXITCODE -ne 0) { throw 'Stop failed' }
    if (docker --context desktop-linux compose -f "$folder\compose.yaml" ps -q) { throw 'Still running' }
    if ((Get-Content "$folder\data\example.txt") -ne 'keep' -or
        (Get-Content "$folder\.env" -Tail 1) -ne '# preserve this customization') {
        throw 'Lost local settings or files'
    }
} finally {
    docker --context desktop-linux compose -f "$folder\compose.yaml" down -v
    $env:COMPOSE_PROJECT_NAME, $env:IMAGE_TAG, $env:APP_PORT, $env:APP_BIND_ADDRESS = $previous
    if ((Resolve-Path -LiteralPath $folder).Path -eq (Join-Path $env:TEMP "$project with spaces")) {
        Remove-Item -LiteralPath $folder -Recurse -Force
    }
}
