<#
Ambiluz installer for Windows 10/11 - Skydimo monitor ambient light.

  irm https://raw.githubusercontent.com/SrNoelll/skydimo-windows/main/install.ps1 | iex

Options (from a clone: .\install.ps1 -Uninstall, or from the web:
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/SrNoelll/skydimo-windows/main/install.ps1))) -Uninstall)

  -Yes            do not ask questions
  -Uninstall      remove Ambiluz (your settings in %APPDATA%\Ambiluz stay)
  -NoAutostart    do not start Ambiluz when you log in
  -NoIntegration  no Start menu shortcut, PATH entry or autostart (for testing)
  -NoLaunch       do not open the app at the end
  -InstallDir     install somewhere other than %LOCALAPPDATA%\Ambiluz

Everything is installed for the current user only: no administrator rights needed.
#>
[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$Uninstall,
    [switch]$NoAutostart,
    [switch]$NoIntegration,
    [switch]$NoLaunch,
    [string]$InstallDir = ""
)

function Install-Ambiluz {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'

    $Repo = 'SrNoelll/skydimo-windows'
    $Branch = 'main'
    if (-not $InstallDir) { $InstallDir = Join-Path $env:LOCALAPPDATA 'Ambiluz' }
    $Venv = Join-Path $InstallDir 'venv'
    $VPy = Join-Path $Venv 'Scripts\python.exe'
    $Gui = Join-Path $Venv 'Scripts\ambiluz-gui.exe'
    $Cli = Join-Path $Venv 'Scripts\ambiluz.exe'
    $Bin = Join-Path $InstallDir 'bin'
    $Icon = Join-Path $InstallDir 'ambiluz.ico'
    $Shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Ambiluz.lnk'
    $ConfigFile = Join-Path $env:APPDATA 'Ambiluz\config.json'
    $RunKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'

    function Say($m)  { Write-Host "==> $m" -ForegroundColor Cyan }
    function Ok($m)   { Write-Host " OK $m" -ForegroundColor Green }
    function Warn($m) { Write-Host "  ! $m" -ForegroundColor Yellow }
    function Ask($q) {
        if ($Yes) { return $true }
        $a = Read-Host "$q [Y/n]"
        return ($a -eq '' -or $a -match '^[YySs]')
    }
    function Stop-Running {
        if (Test-Path $Cli) {
            try { & $Cli --quit 2>$null | Out-Null } catch { }
            Start-Sleep -Milliseconds 1500
        }
    }
    function Remove-FromUserPath($dir) {
        $p = [Environment]::GetEnvironmentVariable('Path', 'User')
        if ($p) {
            $parts = $p.Split(';') | Where-Object { $_ -and ($_.TrimEnd('\') -ne $dir.TrimEnd('\')) }
            [Environment]::SetEnvironmentVariable('Path', ($parts -join ';'), 'User')
        }
    }

    # ------------------------------------------------------------- uninstall
    if ($Uninstall) {
        Say "Removing Ambiluz"
        Stop-Running
        Remove-ItemProperty -Path $RunKey -Name 'Ambiluz' -ErrorAction SilentlyContinue
        Remove-Item $Shortcut -Force -ErrorAction SilentlyContinue
        Remove-FromUserPath $Bin
        Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
        Ok "Uninstalled (your settings stay in $env:APPDATA\Ambiluz)."
        return
    }

    # ---------------------------------------------------------------- python
    function Find-Python {
        $cands = @()
        $launchers = @()
        if (Get-Command py -ErrorAction SilentlyContinue) { $launchers += 'py' }
        $userPy = Join-Path $env:LOCALAPPDATA 'Programs\Python\Launcher\py.exe'
        if (Test-Path $userPy) { $launchers += $userPy }
        foreach ($l in $launchers) {
            foreach ($v in '-3.12', '-3.13', '-3.11', '-3.10', '-3') { $cands += , @($l, $v) }
        }
        foreach ($n in 'python', 'python3') {
            if (Get-Command $n -ErrorAction SilentlyContinue) { $cands += , @($n) }
        }
        foreach ($c in $cands) {
            $exe = $c[0]
            $extra = @($c | Select-Object -Skip 1)
            try {
                $out = & $exe @extra -c "import sys; print(sys.executable if sys.version_info >= (3, 10) else '')" 2>$null
            } catch { continue }
            if ($LASTEXITCODE -eq 0 -and $out) {
                $out = "$out".Trim()
                if ($out -and (Test-Path $out)) { return $out }
            }
        }
        return $null
    }

    Say "Looking for Python 3.10 or newer"
    $Py = Find-Python
    if (-not $Py) {
        Warn "Python 3.10+ was not found."
        if ((Get-Command winget -ErrorAction SilentlyContinue) -and (Ask "Install Python 3.12 with winget (current user only)?")) {
            winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
            $Py = Find-Python
        }
        if (-not $Py) {
            throw "Install Python 3.10+ from https://www.python.org/downloads/windows/ and run this installer again."
        }
    }
    Ok "Python: $Py"

    # ---------------------------------------------------------------- source
    $Src = $null
    $Tmp = $null
    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot 'ambiluz\__main__.py'))) {
        $Src = $PSScriptRoot
    } else {
        Say "Downloading Ambiluz from GitHub ($Repo)"
        $Tmp = Join-Path ([IO.Path]::GetTempPath()) ("ambiluz-" + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $Tmp | Out-Null
        $zip = Join-Path $Tmp 'src.zip'
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing "https://github.com/$Repo/archive/refs/heads/$Branch.zip" -OutFile $zip
        Expand-Archive -Path $zip -DestinationPath $Tmp -Force
        $Src = (Get-ChildItem $Tmp -Directory | Select-Object -First 1).FullName
    }

    try {
        # ---------------------------------------------------- environment
        Say "Installing to $InstallDir"
        Stop-Running
        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        $venvOk = $false
        if (Test-Path $VPy) {
            try {
                & $VPy -c "import sys" 2>$null
                $venvOk = ($LASTEXITCODE -eq 0)
            } catch { $venvOk = $false }
        }
        if (-not $venvOk) {
            if (Test-Path $Venv) { Remove-Item $Venv -Recurse -Force }
            & $Py -m venv $Venv
            if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment" }
        }
        Say "Installing PySide6, numpy, pyserial, soundcard and dxcam (this can take a minute)"
        & $VPy -m pip install --disable-pip-version-check -q --upgrade pip
        & $VPy -m pip install --disable-pip-version-check -q --upgrade "$Src"
        if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
        & $VPy -m pip install --disable-pip-version-check -q --force-reinstall --no-deps "$Src"
        if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
        Copy-Item (Join-Path $Src 'ambiluz\icon.ico') $Icon -Force
        Ok "Installed the app"

        if (-not $NoIntegration) {
            # Start menu shortcut
            $ws = New-Object -ComObject WScript.Shell
            $lnk = $ws.CreateShortcut($Shortcut)
            $lnk.TargetPath = $Gui
            $lnk.WorkingDirectory = $InstallDir
            $lnk.IconLocation = $Icon
            $lnk.Description = 'Skydimo LED strip: screen sync, music and effects'
            $lnk.Save()

            # 'ambiluz' command
            New-Item -ItemType Directory -Force -Path $Bin | Out-Null
            Set-Content -Path (Join-Path $Bin 'ambiluz.cmd') -Encoding ASCII -Value "@`"$Cli`" %*"
            $p = [Environment]::GetEnvironmentVariable('Path', 'User')
            if (-not $p) { $p = '' }
            if (($p.Split(';') | ForEach-Object { $_.TrimEnd('\') }) -notcontains $Bin.TrimEnd('\')) {
                [Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';' + $Bin).TrimStart(';'), 'User')
            }
            Ok "Added Ambiluz to the Start menu and the 'ambiluz' command (open a new terminal to use it)"

            # Start on login (default). Respect a previous "autostart": false.
            $disabled = (Test-Path $ConfigFile) -and ((Get-Content $ConfigFile -Raw) -match '"autostart":\s*false')
            if ($NoAutostart) {
                Remove-ItemProperty -Path $RunKey -Name 'Ambiluz' -ErrorAction SilentlyContinue
                & $VPy -c "import json,os,sys; p=sys.argv[1]; os.makedirs(os.path.dirname(p),exist_ok=True); d=json.load(open(p,encoding='utf-8')) if os.path.exists(p) else {'config_version':2}; d['autostart']=False; json.dump(d,open(p,'w',encoding='utf-8'),indent=2,ensure_ascii=False)" $ConfigFile
            } elseif (-not $disabled) {
                Set-ItemProperty -Path $RunKey -Name 'Ambiluz' -Value "`"$Gui`" --minimized"
                Ok "Ambiluz will start automatically when you log in (change it in Settings > System)"
            }
        }

        # -------------------------------------------------------- hardware
        $dev = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match 'VID_1A86&PID_7523' }
        if (-not $dev) {
            Warn "No Skydimo controller (CH340) is plugged in right now. Plug it in: Ambiluz finds it by itself."
        } elseif ($dev | Where-Object { $_.Status -ne 'OK' }) {
            Warn "The CH340 USB driver does not look installed. Windows Update usually installs it; otherwise get CH341SER from https://www.wch-ic.com/downloads/CH341SER_EXE.html"
        }
        $official = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match 'skydimo' }
        if ($official) {
            Warn "The official Skydimo app is running. Only one program can use the LED strip: close it (and remove it from startup) before using Ambiluz."
        }

        Write-Host ""
        Ok "Done! Open Ambiluz from the Start menu, or run: ambiluz"
        if (-not $NoLaunch) { Start-Process -FilePath $Gui }
    } finally {
        if ($Tmp) { Remove-Item $Tmp -Recurse -Force -ErrorAction SilentlyContinue }
    }
}

Install-Ambiluz
