<#
.SYNOPSIS
  Links skyscape\ into every installed Blender 5.0 or later, so each one loads the extension straight from this
  repo (edit -> restart Blender).

.DESCRIPTION
  For each "C:\Program Files\Blender Foundation\Blender X.Y" from 5.0 on it creates a directory junction (no admin rights):
      %APPDATA%\Blender Foundation\Blender\X.Y\extensions\user_default\skyscape -> <repo>\skyscape
  An *installed copy* of SkyScape there is replaced; anything else with that name is left alone. Blender then runs
  whatever branch is checked out.

  Unless -NoEnable is given, it also enables bl_ext.user_default.skyscape in each version's saved Preferences,
  using a background Blender. Skipped for a version that is running (it would overwrite the prefs on exit) or
  that has no saved Preferences yet.

  Same pattern as the Foil UV and BakeSeamless link scripts.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File link_blender.ps1
  powershell -ExecutionPolicy Bypass -File link_blender.ps1 -NoEnable
#>
param([switch]$NoEnable)

$ErrorActionPreference = 'Stop'
$Name = 'skyscape'
$Module = "bl_ext.user_default.$Name"
$Source = Join-Path $PSScriptRoot $Name
$BlenderRoot = Join-Path $env:ProgramFiles 'Blender Foundation'
$UserRoot = Join-Path $env:APPDATA 'Blender Foundation\Blender'

if (-not (Test-Path (Join-Path $Source 'blender_manifest.toml'))) { throw "Extension source not found: $Source" }

$running = @(Get-Process blender -ErrorAction SilentlyContinue | ForEach-Object { $_.Path })

$installs = Get-ChildItem $BlenderRoot -Directory -Filter 'Blender *' -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^Blender (\d+\.\d+)$' -and [version]$Matches[1] -ge [version]'5.0' } | Sort-Object Name
if (-not $installs) { throw "No Blender 5.0 or later found under $BlenderRoot" }

foreach ($inst in $installs) {
    $ver = $inst.Name -replace '^Blender ', ''
    $exe = Join-Path $inst.FullName 'blender.exe'
    $isRunning = $running -contains $exe
    $repo = Join-Path $UserRoot "$ver\extensions\user_default"
    $link = Join-Path $repo $Name
    Write-Host "Blender $ver" -ForegroundColor Cyan

    New-Item -ItemType Directory -Force -Path $repo | Out-Null
    $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
    $linked = $false

    if ($item -and $item.LinkType) {
        $target = @($item.Target)[0]
        if ($target -and (Test-Path $target) -and ((Resolve-Path $target).Path -eq (Resolve-Path $Source).Path)) {
            Write-Host "  already linked"; $linked = $true
        } else {
            # Remove only the link itself (Remove-Item -Recurse on a junction in PowerShell 5.1 deletes its target).
            cmd /c rmdir "`"$link`"" | Out-Null
            Write-Host "  removed old link -> $target"
        }
    } elseif ($item) {
        $manifest = Join-Path $link 'blender_manifest.toml'
        if (-not ((Test-Path $manifest) -and (Select-String -Path $manifest -SimpleMatch 'id = "skyscape"' -Quiet))) {
            Write-Warning "  $link exists but isn't SkyScape -- leaving it alone."
            continue
        }
        if ($isRunning) {
            Write-Warning "  an installed copy is there and Blender $ver is running -- close it and re-run."
            continue
        }
        Remove-Item -LiteralPath $link -Recurse -Force
        Write-Host "  removed old installed copy"
    }

    if (-not $linked) {
        New-Item -ItemType Junction -Path $link -Target $Source | Out-Null
        Write-Host "  linked -> $Source" -ForegroundColor Green
    }

    if ($NoEnable) { continue }
    if ($isRunning) { Write-Host "  (running -- not touching its Preferences; enable SkyScape there if needed)"; continue }
    if (-not (Test-Path (Join-Path $UserRoot "$ver\config\userpref.blend"))) {
        Write-Host "  (no saved Preferences yet -- enable SkyScape on first launch)"; continue
    }
    $py = "import addon_utils, bpy`n" +
          "bpy.ops.extensions.repo_refresh_all()`n" +
          "loaded, _ = addon_utils.check('$Module')`n" +
          "if loaded: print('SKY: already enabled')`n" +
          "else:`n" +
          "    m = addon_utils.enable('$Module', default_set=True)`n" +
          "    if m: bpy.ops.wm.save_userpref(); print('SKY: enabled')`n" +
          "    else: print('SKY: enable FAILED')`n"
    $script = Join-Path $env:TEMP "sky_enable_$ver.py"
    [IO.File]::WriteAllText($script, $py)   # UTF-8, no BOM
    $ErrorActionPreference = 'Continue'     # native stderr must not abort the script (TreeGen lesson)
    $out = & $exe -b --python $script 2>&1 | Out-String
    $ErrorActionPreference = 'Stop'
    Remove-Item $script -ErrorAction SilentlyContinue
    $msg = ($out -split "`r?`n" | Where-Object { $_ -like 'SKY:*' }) -join ' '
    if (-not $msg) { $msg = 'SKY: could not determine (check Blender output)' }
    Write-Host "  $($msg -replace 'SKY: ', 'extension ')"
}
