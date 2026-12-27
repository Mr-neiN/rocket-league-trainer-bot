# Installs the bots, or updates them, keeping what they learned about you.
# Usually started by double-clicking install.cmd.
param(
    [string]$Folder = "$env:USERPROFILE\adaptive-bot",
    [string]$ShortcutFolder = [Environment]::GetFolderPath('Desktop'),
    [ValidateSet('', 'Epic', 'Steam')][string]$Launcher = '',
    [switch]$Update  # Rival updating itself: leaves the shortcut and unchanged packages alone
)
$ErrorActionPreference = 'Stop'

function Find-Launcher {
    $steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
    if ($steam) {
        $libraries = @($steam)
        $list = "$steam\steamapps\libraryfolders.vdf"
        if (Test-Path $list) {
            $libraries += [regex]::Matches((Get-Content $list -Raw), '"path"\s+"([^"]+)"') |
                ForEach-Object { $_.Groups[1].Value -replace '\\\\', '\' }
        }
        foreach ($l in $libraries) {
            if (Test-Path "$l\steamapps\appmanifest_252950.acf") { return 'Steam' }
        }
    }
    # Epic leaves different traces depending on its version: a Start menu link
    # (Sugar is its name for Rocket League), an uninstall entry, or a manifest.
    $links = [Environment]::GetFolderPath('StartMenu'), [Environment]::GetFolderPath('CommonStartMenu') |
        ForEach-Object { Get-ChildItem $_ -Recurse -Filter *.url -ErrorAction SilentlyContinue }
    if ($links | Select-String -Pattern 'com\.epicgames.*Sugar' -Quiet) { return 'Epic' }
    $lists = 'HKCU:\Software', 'HKLM:\Software', 'HKLM:\Software\WOW6432Node' |
        ForEach-Object { "$_\Microsoft\Windows\CurrentVersion\Uninstall\*" }
    $game = Get-ItemProperty $lists -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like 'Rocket League*' -and $_.UninstallString -like '*com.epicgames*' }
    if ($game) { return 'Epic' }
    $manifests = "$env:ProgramData\Epic\EpicGamesLauncher\Data\Manifests\*.item"
    if (Select-String -Path $manifests -Pattern '"AppName":\s*"Sugar"' -Quiet -ErrorAction SilentlyContinue) { return 'Epic' }
    return ''
}

$RLBotVersion = 'v5.0.1'
$RLBotHash = 'ead8a7d0517ae79998dee6490c5955d3634cbc7d9281adaa5a1fb1e01e11a4d8'

function Install-RLBot {
    if ((Test-Path "$Folder\RLBotServer.exe") -or (Test-Path "$env:LOCALAPPDATA\RLBot5\bin\RLBotServer.exe")) { return }
    $part = "$Folder\RLBotServer.exe.part"
    $ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads crawl
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing "https://github.com/RLBot/core/releases/download/$RLBotVersion/RLBotServer.exe" -OutFile $part
    if ((Get-FileHash $part -Algorithm SHA256).Hash -ne $RLBotHash) {
        Remove-Item $part
        throw 'The RLBot download is not the expected file, so it was deleted.'
    }
    Move-Item $part "$Folder\RLBotServer.exe"
}

function Stop-Helper {  # it would keep files of the old version in use
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like "*$Folder\web\helper.py*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Add-Shortcut {
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$ShortcutFolder\Rival.lnk")
    $s.TargetPath = "$Folder\venv\Scripts\pythonw.exe"
    $s.Arguments = "`"$Folder\web\helper.py`" --open"
    $s.WorkingDirectory = $Folder
    $s.Description = 'Start matches and see your coach report'
    $s.Save()
}

try {
    $Folder = [IO.Path]::GetFullPath($Folder).TrimEnd('\')
    if ($Folder.Length -gt 100) { throw "This path is too long, choose a shorter one: $Folder" }
    if ((Test-Path $Folder) -and (Get-ChildItem $Folder -Force | Select-Object -First 1) -and -not (Test-Path "$Folder\src\rival.py")) {
        throw "$Folder already holds something else. Choose another folder: install.cmd -Folder C:\another\place"
    }

    $before = ''  # what an earlier installation used
    if (Test-Path "$Folder\matches\1v1.toml") {
        $before = [regex]::Match((Get-Content "$Folder\matches\1v1.toml" -Raw), '(?m)^launcher = "(\w+)"').Groups[1].Value
    }

    # Look before changing anything: files in use would leave it half updated.
    $busy = Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -like "$Folder\*" -and $_.CommandLine -notlike "*$Folder\web\helper.py*"
    }
    if ($busy) {
        throw "The bots are still in use. Close Rocket League and any PowerShell window a match was started from, then run this again. Nothing was changed."
    }
    Stop-Helper
    Start-Sleep 1

    Write-Host "1/5  Copying to $Folder"
    if ($PSScriptRoot -ne $Folder) {
        robocopy $PSScriptRoot $Folder /E /XD venv profiles .git __pycache__ .pytest_cache /XF .env VERSION /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw 'Copying the files failed. Close the bots if they are running, then try again.' }
    }

    Write-Host '2/5  Checking for uv, which installs Python'
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            throw 'Install uv from https://docs.astral.sh/uv, then run this again.'
        }
        winget install --id astral-sh.uv --exact --source winget
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            throw 'uv is not available yet. Open this installer again; if that does not help, restart the PC.'
        }
    }

    Write-Host '3/5  Installing the bots (about 200 MB to download, 1.2 GB on disk)'
    $needed = (Get-FileHash "$Folder\requirements.txt").Hash
    $have = Get-Content "$Folder\venv\installed.txt" -ErrorAction SilentlyContinue
    if ($Update -and $have -eq $needed) {
        Write-Host '     Nothing new needed'
    } else {
        if ($Update) {  # into what is there: if this fails, for example offline, the old packages still work
            uv pip install --python "$Folder\venv\Scripts\python.exe" --index-strategy unsafe-best-match -r "$Folder\requirements.txt"
        } else {
            powershell -NoProfile -ExecutionPolicy Bypass -File "$Folder\setup.ps1"
        }
        if ($LASTEXITCODE) { throw 'Setting up the bots failed; the reason is shown above.' }
        Set-Content "$Folder\venv\installed.txt" $needed
    }

    Write-Host '4/5  Getting RLBot, which connects the bots to the game (6 MB)'
    Install-RLBot

    Write-Host '5/5  Setting up the matches and the shortcut'
    if (-not $Launcher) { $Launcher = Find-Launcher }
    if (-not $Launcher) { $Launcher = $before }
    if ($Launcher) {
        foreach ($f in Get-ChildItem "$Folder\matches\*.toml") {
            $text = [IO.File]::ReadAllText($f.FullName) -replace '(?m)^launcher = "\w+"', "launcher = `"$Launcher`""
            [IO.File]::WriteAllText($f.FullName, $text)  # UTF-8 without a byte order mark
        }
        Write-Host "     Rocket League starts through $Launcher"
    } else {
        Write-Host '     Rocket League was not found, so matches will use Epic. On Steam, run: install.cmd -Launcher Steam'
    }
    if (-not $Update) { Add-Shortcut }
    # Last, so that an update that failed half way is tried again.
    if ($PSScriptRoot -ne $Folder) { Copy-Item "$PSScriptRoot\VERSION" "$Folder\VERSION" -Force }

    Write-Host "`nInstalled. Before your first match:" -ForegroundColor Green
    Write-Host '  - Turn Easy Anti-Cheat off for Rocket League (and back on to play online)'
    Write-Host '  - In the video settings, turn vsync off and cap the frame rate at 120 or 240'
    Write-Host 'Then open "Rival" on your desktop and press a button to start a match.'
} catch {
    Write-Host "`nNot installed: $_" -ForegroundColor Red
    exit 1
}
