[CmdletBinding()]
param(
    [string]$PythonVersion = "3.12.8",
    [string]$OutputDir = "dist",
    [string]$ArchiveName = "pytoolbox-portable-win-amd64.zip"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$OutPath = Join-Path $RepoRoot $OutputDir
$StageRoot = Join-Path $OutPath "stage"
$AppDir = Join-Path $StageRoot "pytoolbox"
$EmbedZipName = "python-$PythonVersion-embed-amd64.zip"
$EmbedZipPath = Join-Path $StageRoot $EmbedZipName
$EmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/$EmbedZipName"
$ArchivePath = Join-Path $OutPath $ArchiveName

if (Test-Path $StageRoot) {
    Remove-Item -Recurse -Force $StageRoot
}
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null

Write-Host "Downloading Windows Embeddable Python $PythonVersion..."
Invoke-WebRequest -Uri $EmbedUrl -OutFile $EmbedZipPath

Write-Host "Extracting Embeddable Python..."
Expand-Archive -Path $EmbedZipPath -DestinationPath $AppDir -Force
Remove-Item -Force $EmbedZipPath

# Enable site-packages in python312._pth
$PthFile = Get-ChildItem -Path $AppDir -Filter "python*._pth" | Select-Object -First 1
if (-not $PthFile) {
    throw "Could not find python*._pth in $AppDir"
}
$PthLines = Get-Content -Path $PthFile.FullName
$UpdatedLines = $PthLines | ForEach-Object {
    if ($_ -eq "#import site") { "import site" } else { $_ }
}
if ($UpdatedLines -notcontains "Lib\site-packages") {
    $UpdatedLines = @("Lib\site-packages") + $UpdatedLines
}
Set-Content -Path $PthFile.FullName -Value $UpdatedLines -Encoding ASCII

$SitePackages = Join-Path $AppDir "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null

Write-Host "Installing pytoolbox, pytoolbox-gui, and dependencies via uv..."
uv pip install `
    --target $SitePackages `
    --python-version 3.12 `
    --python-platform x86_64-pc-windows-msvc `
    --no-cache `
    (Join-Path $RepoRoot "packages\pytoolbox") `
    (Join-Path $RepoRoot "packages\pytoolbox-gui")
if ($LASTEXITCODE -ne 0) {
    throw "uv pip install failed with exit code $LASTEXITCODE"
}

# Launcher batch files (store locks/history inside ./state unless PYTOOLBOX_STATE_DIR is already set)
$CliBat = @"
@echo off
setlocal
if not defined PYTOOLBOX_STATE_DIR set "PYTOOLBOX_STATE_DIR=%~dp0state"
"%~dp0python.exe" -m pytoolbox.cli %*
exit /b %ERRORLEVEL%
"@
Set-Content -Path (Join-Path $AppDir "pytoolbox.bat") -Value $CliBat -Encoding ASCII

$GuiBat = @"
@echo off
setlocal
if not defined PYTOOLBOX_STATE_DIR set "PYTOOLBOX_STATE_DIR=%~dp0state"
"%~dp0python.exe" -m pytoolbox.cli gui %*
exit /b %ERRORLEVEL%
"@
Set-Content -Path (Join-Path $AppDir "pytoolbox-gui.bat") -Value $GuiBat -Encoding ASCII

$ReadmeTxt = @"
pytoolbox Portable (Windows x64)
================================

1. CLI usage:
   pytoolbox.bat list
   pytoolbox.bat --help

2. Web GUI usage:
   Double-click pytoolbox-gui.bat (or run it from a terminal).

Locks and execution history are stored in the local "state" folder next to the
launcher unless PYTOOLBOX_STATE_DIR is already set in your environment.
"@
Set-Content -Path (Join-Path $AppDir "README.txt") -Value $ReadmeTxt -Encoding UTF8

if (Test-Path $ArchivePath) {
    Remove-Item -Force $ArchivePath
}
Write-Host "Creating portable ZIP: $ArchivePath"
Compress-Archive -Path $AppDir -DestinationPath $ArchivePath -CompressionLevel Optimal

Write-Host "Done: $ArchivePath"
