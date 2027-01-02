# Makes setup\Rival-Setup.exe from the files in this folder's parent. Needs only Windows and git.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$out = "$PSScriptRoot\Rival-Setup.exe"
$work = Join-Path $env:TEMP "rival-build-$PID"
$version = (Get-Content "$root\VERSION" -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "VERSION is not like 1.2.3: $version" }
New-Item -ItemType Directory $work | Out-Null
try {
    # What git knows or would add, without what only developers need.
    $files = git -C $root ls-files --cached --others --exclude-standard
    if ($LASTEXITCODE) { throw 'git could not list the files.' }
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    $zip = [IO.Compression.ZipFile]::Open("$work\rival.zip", 'Create')
    foreach ($f in $files) {
        if ($f -match '^(tests|setup)/' -or $f -in '.gitignore', '.gitattributes', 'pytest.ini', 'requirements-tests.txt') { continue }
        if (-not (Test-Path -LiteralPath "$root\$f")) { continue }  # deleted, but not committed yet
        [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, "$root\$f", $f)
    }
    $zip.Dispose()
    Set-Content "$work\info.cs" "[assembly: System.Reflection.AssemblyTitle(`"Rival Setup`")] [assembly: System.Reflection.AssemblyProduct(`"Rival`")] [assembly: System.Reflection.AssemblyVersion(`"$version.0`")]"
    & "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize /warnaserror "/out:$out" `
        "/resource:$work\rival.zip,rival.zip" /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll `
        "$PSScriptRoot\Setup.cs" "$work\info.cs"
    if ($LASTEXITCODE) { throw 'Compiling failed.' }
    '{0}  {1:N1} MB  version {2}' -f $out, ((Get-Item $out).Length / 1MB), $version
} finally {
    Remove-Item -Recurse -Force $work
}
