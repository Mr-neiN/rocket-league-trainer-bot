# Creates the Python environment the bots run in. Run once, after the folder is
# in its final place (a short path: Windows fails to load DLLs from very long ones).
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if ($PSScriptRoot.Length -gt 100) { throw "This folder's path is too long. Move it somewhere like C:\Users\you\adaptive-bot first." }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'This needs uv, which also installs the right Python. Run: winget install astral-sh.uv   Then open a new PowerShell window and try again.'
}
uv venv --clear --python 3.12 venv
if ($LASTEXITCODE) { throw 'Could not create the Python environment.' }
uv pip install --python venv\Scripts\python.exe -r requirements.txt
if ($LASTEXITCODE) { throw 'Installing the bots failed.' }
.\venv\Scripts\python -c "import sys; sys.path[:0] = ['src']; import driver, rival; driver.Network(driver.BRAINS / 'galactus.npz', 0); print('The bots load.')"
if ($LASTEXITCODE) { throw 'Installed, but the bots could not be loaded.' }
Write-Host 'Ready. Start a match with: .\venv\Scripts\python run.py 1v1'
