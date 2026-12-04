<#
.SYNOPSIS
    Build standalone Windows x64 VibeDoc portable ZIP and Inno Setup installer (.exe) with embedded Python 3.12 and native WebView2 launcher.

.EXAMPLE
    .\packaging\build_windows.ps1
    .\packaging\build_windows.ps1 -Version 0.7.0 -SkipInstaller
#>

[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$PythonVersion = "3.12.10",
    [string]$OutputDir = "",
    [switch]$SkipInstaller,
    [switch]$SkipSmoke,
    [ValidateSet("winui3", "winforms")][string]$Shell = "winui3"
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $ScriptDir

if ([string]::IsNullOrWhiteSpace($Version)) {
    $Version = (Get-Content -Raw -Path (Join-Path $RootDir "VERSION")).Trim()
}
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $RootDir "dist"
}

$CacheDir = Join-Path $RootDir ".cache\packaging"
$StageRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("vibedoc-win-build-" + [System.Guid]::NewGuid().ToString("N").Substring(0, 8))
$StageDir = Join-Path $StageRoot ("VibeDoc-" + $Version)

New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
New-Item -ItemType Directory -Force -Path $StageDir | Out-Null

try {
    $LauncherOut = Join-Path $StageRoot "launcher_build"
    $BuildVer = if ($Version -match '^\d+\.\d+\.\d+$') { "$Version.0" } else { "0.7.0.0" }
    Write-Host "==> Building $Shell launcher (v$Version, x64)..."
    if ($Shell -eq "winui3") {
        $Csproj = Join-Path $RootDir "windows\VibeDocWinUI3\VibeDocWinUI3.csproj"
        & dotnet publish $Csproj -c Release -r win-x64 -p:Platform=x64 -p:Version=$Version -p:AssemblyVersion=$BuildVer -p:FileVersion=$BuildVer -o $LauncherOut
        if ($LASTEXITCODE -ne 0) { throw "dotnet publish failed with exit code $LASTEXITCODE" }
        foreach ($required in @("VibeDoc.exe", "Microsoft.UI.Xaml.dll", "coreclr.dll")) {
            if (-not (Test-Path -LiteralPath (Join-Path $LauncherOut $required))) {
                throw "Missing self-contained launcher component: $required"
            }
        }
        Copy-Item -Path (Join-Path $LauncherOut "*") -Destination $StageDir -Recurse -Force
    } else {
        $Csproj = Join-Path $RootDir "windows\VibeDocLauncher\VibeDocLauncher.csproj"
        & dotnet build $Csproj -c Release `
            -p:PlatformTarget=x64 `
            -p:Version=$Version `
            -p:AssemblyVersion=$BuildVer `
            -p:FileVersion=$BuildVer `
            -o $LauncherOut
        if ($LASTEXITCODE -ne 0) {
            throw "dotnet build failed with exit code $LASTEXITCODE"
        }

        # Copy launcher executable and WebView2 runtime bindings
        Copy-Item -Path (Join-Path $LauncherOut "VibeDoc.exe") -Destination $StageDir -Force
        foreach ($dll in @("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll")) {
            $srcDll = Join-Path $LauncherOut $dll
            if (Test-Path $srcDll) {
                Copy-Item -Path $srcDll -Destination $StageDir -Force
            }
        }

        $loaderCandidates = @(
            (Join-Path $LauncherOut "runtimes\win-x64\native\WebView2Loader.dll"),
            (Join-Path $LauncherOut "WebView2Loader.dll")
        )
        $loaderFound = $false
        foreach ($cand in $loaderCandidates) {
            if (Test-Path $cand) {
                Copy-Item -Path $cand -Destination (Join-Path $StageDir "WebView2Loader.dll") -Force
                $loaderFound = $true
                break
            }
        }
        if (-not $loaderFound) {
            throw "WebView2Loader.dll (win-x64) was not produced by dotnet build!"
        }
    }

    # 2. Download & embed official PSF Windows Embeddable Python (zero host Python required)
    $PyZipName = "python-$PythonVersion-embed-amd64.zip"
    $PyZipUrl = "https://www.python.org/ftp/python/$PythonVersion/$PyZipName"
    $PyZipPath = Join-Path $CacheDir $PyZipName

    if (-not (Test-Path $PyZipPath)) {
        Write-Host "==> Downloading official Windows Embeddable Python: $PyZipUrl"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $PyZipUrl -OutFile "$PyZipPath.tmp" -UseBasicParsing
        Move-Item -Path "$PyZipPath.tmp" -Destination $PyZipPath -Force
    } else {
        Write-Host "==> Reusing cached $PyZipPath"
    }

    $PyStageDir = Join-Path $StageDir "python"
    New-Item -ItemType Directory -Force -Path $PyStageDir | Out-Null
    Write-Host "==> Extracting embedded Python into $PyStageDir..."
    Expand-Archive -Path $PyZipPath -DestinationPath $PyStageDir -Force

    # Configure ._pth so embedded Python cleanly resolves VibeDoc's ..\app directory
    $PthFiles = Get-ChildItem -Path $PyStageDir -Filter "python*._pth"
    foreach ($pth in $PthFiles) {
        $content = Get-Content -Raw -Path $pth.FullName
        if ($content -notmatch '\.\.\\app') {
            $content = $content.TrimEnd() + "`r`n..\app`r`n"
            [System.IO.File]::WriteAllText($pth.FullName, $content, [System.Text.UTF8Encoding]::new($false))
        }
    }

    # 3. Stage VibeDoc application sources
    Write-Host "==> Staging VibeDoc application sources..."
    $AppStageDir = Join-Path $StageDir "app"
    New-Item -ItemType Directory -Force -Path $AppStageDir | Out-Null

    foreach ($relativePath in (Get-Content -LiteralPath (Join-Path $ScriptDir "app-files.txt"))) {
        $source = Join-Path $RootDir $relativePath
        $destination = Join-Path $AppStageDir $relativePath
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $destination) | Out-Null
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }
    Copy-Item -LiteralPath (Join-Path $RootDir "LICENSE") -Destination $StageDir -Force

    # 4. Smoke test embedded Python + app.py in packaged mode
    if (-not $SkipSmoke) {
        Write-Host "==> Running Windows standalone backend smoke test..."
        $SmokePy = Join-Path $PyStageDir "python.exe"
        $SmokeApp = Join-Path $AppStageDir "app.py"
        $SmokeData = Join-Path $StageRoot "smoke_data"
        $SmokePort = 18765

        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $SmokePy
        $psi.Arguments = "`"$SmokeApp`" --no-window --port $SmokePort"
        $psi.WorkingDirectory = $AppStageDir
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.EnvironmentVariables["VIBEDOC_PACKAGED"] = "1"
        $psi.EnvironmentVariables["VIBEDOC_DATA_DIR"] = $SmokeData
        $psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1"
        $psi.EnvironmentVariables["PYTHONUTF8"] = "1"
        $psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"

        $proc = [System.Diagnostics.Process]::Start($psi)
        $healthy = $false
        try {
            for ($i = 0; $i -lt 45; $i++) {
                if ($proc.HasExited) {
                    $stderr = $proc.StandardError.ReadToEnd()
                    throw "Embedded backend exited prematurely ($($proc.ExitCode)): $stderr"
                }
                try {
                    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$SmokePort/api/health" -TimeoutSec 2
                    if ($health.ok -eq $true) {
                        $healthy = $true
                        break
                    }
                } catch {
                    Start-Sleep -Milliseconds 150
                }
            }

            if (-not $healthy) {
                throw "Smoke test timed out waiting for /api/health"
            }
            if ($health.version -ne $Version) {
                throw "Version mismatch: got '$($health.version)', expected '$Version'"
            }
            if ($health.packaged -ne $true) {
                throw "Expected packaged=true from /api/health"
            }

            $ws = Invoke-RestMethod -Uri "http://127.0.0.1:$SmokePort/api/workspace" -TimeoutSec 5
            if (-not $ws.ok -or $ws.files.Count -le 0) {
                throw "Workspace payload check failed"
            }
            Write-Host "==> Smoke test PASSED: v$($health.version) ($($ws.files.Count) example files ready)"
        }
        finally {
            if (-not $proc.HasExited) {
                $proc.Kill()
                $proc.WaitForExit(3000) | Out-Null
            }
            $proc.Dispose()
        }
    }

    # 5. Create Portable ZIP
    $ZipName = "VibeDoc-$Version-Windows-x64-portable.zip"
    $ZipPath = Join-Path $OutputDir $ZipName
    if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
    Write-Host "==> Creating portable archive: $ZipPath"
    Compress-Archive -Path $StageDir -DestinationPath $ZipPath -CompressionLevel Optimal

    # 6. Create Inno Setup Installer (.exe) if ISCC is available
    if (-not $SkipInstaller) {
        $Iscc = Get-Command "iscc.exe" -ErrorAction SilentlyContinue
        $IsccPath = if ($Iscc) { $Iscc.Source } else { "" }
        if ([string]::IsNullOrWhiteSpace($IsccPath)) {
            foreach ($cand in @(
                "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
                "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
                "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
            )) {
                if (Test-Path $cand) {
                    $IsccPath = $cand
                    break
                }
            }
        }

        if (-not [string]::IsNullOrWhiteSpace($IsccPath)) {
            $IssPath = Join-Path $RootDir "windows\installer.iss"
            Write-Host "==> Building Windows installer with Inno Setup ($IsccPath)..."
            $ShellDefines = if ($Shell -eq "winui3") { @("/DWinUI3") } else { @() }
            & $IsccPath @ShellDefines `
                "/DAppVersion=$Version" `
                "/DSourceDir=$StageDir" `
                "/DOutputDir=$OutputDir" `
                "/DRepoRoot=$RootDir" `
                $IssPath
            if ($LASTEXITCODE -ne 0) {
                throw "Inno Setup compiler failed with exit code $LASTEXITCODE"
            }
        } else {
            Write-Warning "Inno Setup (ISCC.exe) not found; skipped .exe installer generation (portable .zip was built)."
        }
    }

    Write-Host "==> Done! Windows artifacts in ${OutputDir}:"
    Get-ChildItem -Path $OutputDir -Filter "VibeDoc-$Version-Windows-*" | Format-Table Name, Length -AutoSize
}
finally {
    if (Test-Path $StageRoot) {
        Remove-Item -Path $StageRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
