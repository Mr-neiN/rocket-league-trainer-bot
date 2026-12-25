# Installs the bots, or updates them, keeping what they learned about you.
# Usually started by double-clicking install.cmd.
param(
    [string]$Folder = "$env:USERPROFILE\adaptive-bot",
    [string]$ShortcutFolder = [Environment]::GetFolderPath('Desktop'),
    [ValidateSet('', 'Epic', 'Steam')][string]$Launcher = ''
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
    # Epic may be installed for one user or for everyone; both list the game here.
    $lists = 'HKCU:\Software', 'HKLM:\Software', 'HKLM:\Software\WOW6432Node' |
        ForEach-Object { "$_\Microsoft\Windows\CurrentVersion\Uninstall\*" }
    $game = Get-ItemProperty $lists -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like 'Rocket League*' -and $_.UninstallString -like '*com.epicgames*' }
    if ($game) { return 'Epic' }
    return ''
}

function Add-Shortcut($Name, $Command) {
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$ShortcutFolder\$Name.lnk")
    $s.TargetPath = "$PSHOME\powershell.exe"
    $s.Arguments = "-NoExit -NoProfile -ExecutionPolicy Bypass -Command `"$Command`""
    $s.WorkingDirectory = $Folder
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

    Write-Host "1/4  Copying to $Folder"
    if ($PSScriptRoot -ne $Folder) {
        robocopy $PSScriptRoot $Folder /E /XD venv profiles .git __pycache__ .pytest_cache /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw 'Copying the files failed. Close the bots if they are running, then try again.' }
    }

    Write-Host '2/4  Checking for uv, which installs Python'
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

    Write-Host '3/4  Installing the bots (about 200 MB to download, 1.2 GB on disk)'
    powershell -NoProfile -ExecutionPolicy Bypass -File "$Folder\setup.ps1"
    if ($LASTEXITCODE) { throw 'Setting up the bots failed; the reason is shown above.' }

    Write-Host '4/4  Setting up the matches and shortcuts'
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
    Add-Shortcut 'Rival 1v1' '.\venv\Scripts\python run.py 1v1'
    Add-Shortcut 'Rival 2v2' '.\venv\Scripts\python run.py 2v2'
    Add-Shortcut 'Rival coach' '.\venv\Scripts\python src\coach.py'

    Write-Host "`nInstalled. Before your first match:" -ForegroundColor Green
    Write-Host '  - Install RLBot from https://rlbot.org'
    Write-Host '  - Turn Easy Anti-Cheat off for Rocket League (and back on to play online)'
    Write-Host '  - In the video settings, turn vsync off and cap the frame rate at 120 or 240'
    Write-Host 'Then use the "Rival 1v1" or "Rival 2v2" shortcut on your desktop.'
} catch {
    Write-Host "`nNot installed: $_" -ForegroundColor Red
    exit 1
}
