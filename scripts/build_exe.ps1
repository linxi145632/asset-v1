$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Entry = Join-Path $Root "src\main.py"
$Icon = Join-Path $Root "assets\app_icon.ico"
$Name = "NovelAssetGenerator"

if (!(Test-Path $Python)) {
    Write-Host "Python virtual environment not found: $Python"
    exit 1
}

& $Python -m pip show pyinstaller | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "PyInstaller is not installed. Installing..."
    & $Python -m pip install pyinstaller
}

& $Python -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --name $Name `
    --icon $Icon `
    --paths (Join-Path $Root "src") `
    --distpath (Join-Path $Root "dist") `
    --workpath (Join-Path $Root "build") `
    --specpath (Join-Path $Root "build") `
    $Entry

Write-Host ""
Write-Host "Build finished:"
Write-Host (Join-Path $Root "dist\$Name\$Name.exe")
