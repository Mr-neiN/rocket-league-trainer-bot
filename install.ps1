# Installs the bots, or updates them, keeping what they learned about you.
# Usually started by double-clicking install.cmd.
param(
    [string]$Folder = "$env:USERPROFILE\adaptive-bot",
    [string]$ShortcutFolder = [Environment]::GetFolderPath('Desktop'),
    [ValidateSet('', 'Epic', 'Steam')][string]$Launcher = '',
    [switch]$ListOld,    # only say where older copies are
    [switch]$RemoveOld,  # move them to the Recycle Bin once this one is installed
    [string]$LookIn = '',  # for tests: look for older copies only in these folders (a;b)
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

function Stop-Helper($Of = $Folder) {  # it would keep files of the old version in use
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.Contains("$Of\web\helper.py") } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Test-OldCopy([string]$Path) {
    # Only what an installer of ours made: never a download without its Python environment, or somebody's git copy.
    foreach ($f in 'src\rival.py', 'web\helper.py', 'run.py', 'install.ps1', 'venv\Scripts\python.exe') {
        if (-not (Test-Path -LiteralPath "$Path\$f")) { return $false }
    }
    if (-not ((Test-Path -LiteralPath "$Path\nexto\nexto-model.pt") -or (Test-Path -LiteralPath "$Path\brains\galactus.npz"))) { return $false }
    if ((Test-Path -LiteralPath "$Path\.git") -or ((Get-Item -LiteralPath $Path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { return $false }
    foreach ($other in $Folder, $PSScriptRoot) {  # not this one, and nothing that holds it or is in it
        if ("$other\".StartsWith("$Path\", 'OrdinalIgnoreCase') -or "$Path\".StartsWith("$other\", 'OrdinalIgnoreCase')) { return $false }
    }
    $theirs = $mine = [version]'0.0.0'  # versions before 1.0.0 did not say
    if (Test-Path -LiteralPath "$Path\VERSION") { [void][version]::TryParse((Get-Content -LiteralPath "$Path\VERSION" -Raw).Trim(), [ref]$theirs) }
    [void][version]::TryParse((Get-Content "$PSScriptRoot\VERSION" -Raw).Trim(), [ref]$mine)
    return $theirs -le $mine
}

function Find-OldCopies {
    $places = New-Object Collections.Generic.List[string]
    if ($LookIn) {
        $roots = $LookIn -split ';'
    } else {
        $link = "$ShortcutFolder\Rival.lnk"
        if (Test-Path $link) { $places.Add((New-Object -ComObject WScript.Shell).CreateShortcut($link).WorkingDirectory) }
        foreach ($p in Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'") {
            if ($p.CommandLine -match '"([^"]+)\\web\\helper\.py"') { $places.Add($Matches[1]) }
        }
        $roots = @($env:USERPROFILE, [Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('MyDocuments'), "$env:USERPROFILE\Downloads")
    }
    $now = $roots
    for ($depth = 0; $depth -lt 3; $depth++) {
        $now = @(foreach ($r in $now) {
            Get-ChildItem -LiteralPath $r -Directory -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -notmatch '^(\.|AppData$|node_modules$|venv$)' -and -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) } |
                ForEach-Object { $_.FullName }
        }) | Select-Object -Unique
        foreach ($d in $now) { if (Test-Path -LiteralPath "$d\src\rival.py") { $places.Add($d) } }
    }
    $places | Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') } | Sort-Object -Unique | Where-Object { Test-OldCopy $_ }
}

function Remove-OldCopy([string]$Old) {
    if (-not (Test-OldCopy $Old)) { return }
    Stop-Helper $Old
    Start-Sleep 1
    if (Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$Old\", 'OrdinalIgnoreCase') }) {
        Write-Host "NOTE: The older copy is still in use, so it stays: $Old"
        return
    }
    if (Test-Path -LiteralPath "$Old\profiles") {
        # What is already here is newer or as good. Anything else comes along.
        robocopy "$Old\profiles" "$Folder\profiles" /E /XC /XN /XO /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { Write-Host "     Its progress could not be copied, so it stays: $Old"; return }
    }
    # 1 GB that can be downloaded again would not fit in many a Recycle Bin.
    Remove-Item -LiteralPath "$Old\venv" -Recurse -Force
    Add-Type -AssemblyName Microsoft.VisualBasic
    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($Old, 'OnlyErrorDialogs', 'SendToRecycleBin')
    Write-Host "     Moved to the Recycle Bin: $Old"
    $steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
    if ($steam -and (Get-ChildItem "$steam\userdata\*\config\shortcuts.vdf" -ErrorAction SilentlyContinue |
            Where-Object { [IO.File]::ReadAllText($_.FullName).Contains("$Old\") })) {
        Write-Host "NOTE: Your Steam library still has entries for the old copy. Remove them there, and add new ones as the README says."
    }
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

    if ($ListOld) { Find-OldCopies | ForEach-Object { "OLD: $_" }; exit 0 }
    # Now, because the shortcut may be the only thing that knows where one is.
    $old = @(if (-not $Update) { Find-OldCopies })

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
        winget install --id astral-sh.uv --exact --source winget --disable-interactivity
        $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            throw 'uv is not available yet. Open this installer again; if that does not help, restart the PC.'
        }
    }

    Write-Host '3/5  Installing the bots (up to 60 MB to download, 200 MB on disk with Python)'
    $needed = (Get-FileHash "$Folder\requirements.txt").Hash
    $have = Get-Content "$Folder\venv\installed.txt" -ErrorAction SilentlyContinue
    if ($Update -and $have -eq $needed) {
        Write-Host '     Nothing new needed'
    } else {
        if ($Update) {  # into what is there: if this fails, for example offline, the old packages still work
            uv pip install --python "$Folder\venv\Scripts\python.exe" -r "$Folder\requirements.txt"
        } else {
            powershell -NoProfile -ExecutionPolicy Bypass -File "$Folder\setup.ps1"
        }
        if ($LASTEXITCODE) { throw 'Setting up the bots failed; the reason is shown above.' }
        Set-Content "$Folder\venv\installed.txt" $needed
    }
    if (Test-Path "$Folder\nexto\nexto-model.pt") {  # what versions before 1.2.0 drove with
        Remove-Item -LiteralPath "$Folder\nexto" -Recurse -Force
        if (Test-Path "$Folder\venv\Lib\site-packages\torch") {  # 1 GB, only used by that
            uv pip uninstall --python "$Folder\venv\Scripts\python.exe" torch rlgym-compat
        }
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
    foreach ($o in $old) {
        if (-not $RemoveOld) { Write-Host "     An older copy is in $o. To remove it: install.cmd -RemoveOld"; continue }
        try { Remove-OldCopy $o } catch { Write-Host "     Could not remove all of $o`: $_" }  # Rival itself is installed
    }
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
