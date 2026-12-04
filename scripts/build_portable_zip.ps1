[CmdletBinding()]
param(
    [string]$PythonVersion = "3.12.8",
    [string]$OutputDir = "dist",
    [string]$ArchiveName = "",
    [switch]$Obfuscate
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($ArchiveName)) {
    if ($Obfuscate) {
        $ArchiveName = "pytoolbox-portable-obfuscated-win-amd64.zip"
    } else {
        $ArchiveName = "pytoolbox-portable-win-amd64.zip"
    }
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$OutPath = Join-Path $RepoRoot $OutputDir
$StageRoot = Join-Path $OutPath "stage"
$AppDir = Join-Path $StageRoot "pytoolbox"
$RuntimeDir = Join-Path $AppDir "runtime"
$WheelDir = Join-Path $StageRoot "wheels"
$SmokeStateDir = Join-Path $StageRoot "smoke-state"
$PortableAssetsDir = Join-Path $PSScriptRoot "portable"
$LauncherSrc = Join-Path $PSScriptRoot "portable_launcher.py"
$EmbedZipName = "python-$PythonVersion-embed-amd64.zip"
$EmbedZipPath = Join-Path $StageRoot $EmbedZipName
$EmbedUrl = "https://www.python.org/ftp/python/$PythonVersion/$EmbedZipName"
$ArchivePath = Join-Path $OutPath $ArchiveName

if (Test-Path $StageRoot) {
    Remove-Item -Recurse -Force $StageRoot
}
New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null
New-Item -ItemType Directory -Force -Path $WheelDir | Out-Null

Write-Host "Downloading Windows Embeddable Python $PythonVersion..."
Invoke-WebRequest -Uri $EmbedUrl -OutFile $EmbedZipPath

Write-Host "Extracting Embeddable Python into runtime\..."
Expand-Archive -Path $EmbedZipPath -DestinationPath $RuntimeDir -Force
Remove-Item -Force $EmbedZipPath

# Enable site-packages in python312._pth
$PthFile = Get-ChildItem -Path $RuntimeDir -Filter "python*._pth" | Select-Object -First 1
if (-not $PthFile) {
    throw "Could not find python*._pth in $RuntimeDir"
}
$PthLines = Get-Content -Path $PthFile.FullName
$UpdatedLines = $PthLines | ForEach-Object {
    if ($_ -eq "#import site") { "import site" } else { $_ }
}
if ($UpdatedLines -notcontains "Lib\site-packages") {
    $UpdatedLines = @("Lib\site-packages") + $UpdatedLines
}
Set-Content -Path $PthFile.FullName -Value $UpdatedLines -Encoding ASCII

$SitePackages = Join-Path $RuntimeDir "Lib\site-packages"
New-Item -ItemType Directory -Force -Path $SitePackages | Out-Null

Write-Host "Building wheels for pytoolbox and pytoolbox-gui..."
uv build --package pytoolbox --wheel --out-dir $WheelDir
if ($LASTEXITCODE -ne 0) {
    throw "uv build pytoolbox failed with exit code $LASTEXITCODE"
}
uv build --package pytoolbox-gui --wheel --out-dir $WheelDir
if ($LASTEXITCODE -ne 0) {
    throw "uv build pytoolbox-gui failed with exit code $LASTEXITCODE"
}

$Wheels = (Get-ChildItem -Path $WheelDir -Filter "*.whl").FullName
if (-not $Wheels) {
    throw "No wheel files found in $WheelDir"
}

Write-Host "Installing wheels and dependencies via uv..."
uv pip install `
    --target $SitePackages `
    --python-version 3.12 `
    --python-platform x86_64-pc-windows-msvc `
    --no-cache `
    --find-links $WheelDir `
    $Wheels
if ($LASTEXITCODE -ne 0) {
    throw "uv pip install failed with exit code $LASTEXITCODE"
}

$EditablePth = Get-ChildItem -Path $SitePackages -Filter "_editable_impl_*.pth"
if ($EditablePth) {
    throw "Editable .pth detected in site-packages: $($EditablePth.Name -join ', ')"
}

if ($Obfuscate) {
    Write-Host "Compiling pytoolbox and pytoolbox-gui with Cython..."
    foreach ($PkgDir in @("pytoolbox", "pytoolbox_gui")) {
        $InstalledPkg = Join-Path $SitePackages $PkgDir
        if (Test-Path $InstalledPkg) {
            Remove-Item -Recurse -Force $InstalledPkg
        }
    }

    uv run --python 3.12 --with cython --with setuptools `
        python (Join-Path $RepoRoot "scripts\cython_build.py") `
        --repo-root $RepoRoot `
        --dest $SitePackages
    if ($LASTEXITCODE -ne 0) {
        throw "Cython compilation failed with exit code $LASTEXITCODE"
    }
}

Write-Host "Copying launcher and portable assets..."
$LauncherDest = Join-Path $RuntimeDir "_portable_launcher.py"
Copy-Item -Path $LauncherSrc -Destination $LauncherDest -Force
Copy-Item -Path (Join-Path $PortableAssetsDir "*") -Destination $AppDir -Force

# --- Verification checks before creating ZIP ---
Write-Host "Verifying staged package contents..."
foreach ($PkgDir in @("pytoolbox", "pytoolbox_gui")) {
    $PkgPath = Join-Path $SitePackages $PkgDir
    if (-not (Test-Path $PkgPath)) {
        throw "Missing package directory in site-packages: $PkgPath"
    }
}

foreach ($AssetDir in @("templates", "static")) {
    $AssetPath = Join-Path $SitePackages "pytoolbox_gui\$AssetDir"
    if (-not (Test-Path $AssetPath)) {
        throw "Missing pytoolbox_gui asset directory: $AssetPath"
    }
}

if ($Obfuscate) {
    foreach ($PkgDir in @("pytoolbox", "pytoolbox_gui")) {
        $PkgPath = Join-Path $SitePackages $PkgDir
        $PydFiles = Get-ChildItem -Path $PkgPath -Recurse -Filter "*.pyd"
        if (-not $PydFiles) {
            throw "No .pyd files generated in $PkgPath"
        }
        $LeakedPy = Get-ChildItem -Path $PkgPath -Recurse -Filter "*.py" | Where-Object { $_.Name -ne "__init__.py" }
        if ($LeakedPy) {
            throw "Uncompiled .py files found in obfuscated build: $($LeakedPy.FullName -join ', ')"
        }
        $LeakedC = Get-ChildItem -Path $PkgPath -Recurse -Filter "*.c"
        if ($LeakedC) {
            throw "Generated .c files leaked into build: $($LeakedC.FullName -join ', ')"
        }
    }
}

Write-Host "Running smoke tests on staged launchers..."
$CliBatPath = Join-Path $AppDir "pytoolbox.bat"
$PrevStateDir = $env:PYTOOLBOX_STATE_DIR
try {
    $env:PYTOOLBOX_STATE_DIR = $SmokeStateDir

    $ListOutput = & $CliBatPath list
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace(($ListOutput -join ""))) {
        throw "Smoke test failed: pytoolbox.bat list exited with $LASTEXITCODE"
    }

    & $CliBatPath --help | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "Smoke test failed: pytoolbox.bat --help exited with $LASTEXITCODE"
    }

    $EmbeddedPython = Join-Path $RuntimeDir "python.exe"
    & $EmbeddedPython -m py_compile $LauncherDest
    if ($LASTEXITCODE -ne 0) {
        throw "Smoke test failed: _portable_launcher.py failed syntax check"
    }

    & $EmbeddedPython -c "from pytoolbox_gui.server import create_app; app = create_app(); assert app is not None"
    if ($LASTEXITCODE -ne 0) {
        throw "Smoke test failed: pytoolbox_gui.server.create_app() failed with $LASTEXITCODE"
    }
} finally {
    if ($null -eq $PrevStateDir) {
        Remove-Item Env:PYTOOLBOX_STATE_DIR -ErrorAction SilentlyContinue
    } else {
        $env:PYTOOLBOX_STATE_DIR = $PrevStateDir
    }
    if (Test-Path $SmokeStateDir) {
        Remove-Item -Recurse -Force $SmokeStateDir
    }
}

if (Test-Path $ArchivePath) {
    Remove-Item -Force $ArchivePath
}
Write-Host "Creating portable ZIP: $ArchivePath"
Compress-Archive -Path $AppDir -DestinationPath $ArchivePath -CompressionLevel Optimal

if (-not (Test-Path $ArchivePath) -or (Get-Item $ArchivePath).Length -eq 0) {
    throw "Verification failed: archive was not created or is empty: $ArchivePath"
}

Write-Host "Done and verified: $ArchivePath"
