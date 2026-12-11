<#
.SYNOPSIS
    Run the SkyScape test suite under the locally installed Blender app.

.DESCRIPTION
    Wraps `blender --background --python run_tests.py` with the two flags that are
    mandatory locally and easy to forget:

      --factory-startup         Skips user preferences, so no installed copy of the
                                extension or any other add-on is auto-loaded.

      --python-use-system-env   Lets Blender see pytest/ruff in its Python user-site.
                                Blender ignores user-site and PYTHONPATH without it.

    PYTHONPATH is derived from the chosen Blender's own interpreter rather than
    hardcoded, because 5.0 (Python 3.11) and 5.1 (Python 3.13) have different
    user-site directories.

    Same pattern as the TreeGen add-on's wrapper.

.PARAMETER Version
    Which Blender to use. Defaults to 5.1 (local standard); falls back to
    whatever is installed if it is absent.

.PARAMETER TestArgs
    Extra arguments forwarded to run_tests.py, e.g. a specific test file.

.EXAMPLE
    .\run_tests_local.ps1
    Full suite under Blender 5.1.

.EXAMPLE
    .\run_tests_local.ps1 tests/test_package.py
    Single test file.

.EXAMPLE
    .\run_tests_local.ps1 -Version 5.0
    Full suite under Blender 5.0 LTS (the minimum supported version).
#>
[CmdletBinding()]
param(
    # Declared FIRST so bare positional arguments land here, not in $Version.
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)]
    [string[]] $TestArgs,
    [string] $Version = "5.1"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$root = Join-Path "C:\Program Files\Blender Foundation" "Blender $Version"
if (-not (Test-Path $root)) {
    Write-Warning "Blender $Version not found at $root - looking for alternatives."
    $found = Get-ChildItem "C:\Program Files\Blender Foundation" -Directory -ErrorAction SilentlyContinue |
             Where-Object { Test-Path (Join-Path $_.FullName "blender.exe") } |
             Sort-Object Name
    if (-not $found) {
        throw "No Blender install found under C:\Program Files\Blender Foundation."
    }
    $root = $found[0].FullName
    Write-Warning "Falling back to $($found[0].Name)."
}

$blender = Join-Path $root "blender.exe"
if (-not (Test-Path $blender)) { throw "blender.exe not found in $root" }

# Blender's bundled interpreter lives in <root>\<version>\python\bin\python.exe.
$python = Get-ChildItem $root -Recurse -Filter "python.exe" -ErrorAction SilentlyContinue |
          Where-Object { $_.FullName -like "*\python\bin\python.exe" } |
          Select-Object -First 1
if (-not $python) { throw "Bundled python.exe not found under $root" }

# Ask that interpreter where ITS user-site is, so 3.11 vs 3.13 can't be mixed up.
$userSite = & $python.FullName -c "import site; print(site.getusersitepackages())"
$installHint = "  & `"$($python.FullName)`" -m pip install --user --no-warn-script-location pytest pytest-cov coverage ruff"
if (-not (Test-Path $userSite)) {
    throw "User-site not found: $userSite`nInstall the test deps first:`n$installHint"
}
& $python.FullName -c "import pytest" 2>$null
if (-not $?) {
    throw "pytest is not installed for this Blender. Run:`n$installHint"
}

$env:PYTHONPATH = $userSite

Write-Host "Blender    : $blender"
Write-Host "Python     : $($python.FullName)"
Write-Host "PYTHONPATH : $userSite"
Write-Host ""

$blenderArgs = @(
    "--factory-startup",
    "--python-use-system-env",
    "--background",
    "--python", "run_tests.py"
)
if ($TestArgs) { $blenderArgs += @("--") + $TestArgs }

# "Continue", not "Stop", for the native call itself. When the caller merges
# streams (`.\run_tests_local.ps1 2>&1 | ...`), Windows PowerShell 5.1 turns each
# stderr line into an ErrorRecord, and under "Stop" the first one (often
# faulthandler's harmless "Windows fatal exception: access violation") kills this
# script and Blender with it. Pass/fail is carried by the exit code, never stderr.
# Learned the hard way in TreeGen: its Docs/05_Testing.md has the full story.
$ErrorActionPreference = "Continue"
& $blender @blenderArgs
exit $LASTEXITCODE
