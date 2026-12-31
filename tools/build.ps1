param([string]$Daozai = 'E:\software\Daozai\daozai.exe', [switch]$StageOnly)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:PYTHONUTF8 = "1"
$py = (Resolve-Path ".venv\Scripts\python.exe").Path
function Test-BuildCommand {
    if ($LASTEXITCODE -ne 0) { throw "Build step failed ($LASTEXITCODE)" }
}
$dest = if ($StageOnly) {'_work\release152'} else {'out'}
New-Item -ItemType Directory -Force -Path _work,$dest | Out-Null
& $py -m unittest discover -s tests -v
Test-BuildCommand
& $py tools/check.py $Daozai
Test-BuildCommand
if (Test-Path _work/node_modules/@napi-rs/canvas) {
    $env:NODE_PATH=(Resolve-Path _work/node_modules).Path
    node tools/render.cjs
    Test-BuildCommand
}
$plugin = (Resolve-Path 'plugins/isle.mijia/plugin.json').Path
$zip = Join-Path (Resolve-Path '_work').Path "pack-$([guid]::NewGuid().ToString('N')).zip"
& $Daozai --plugin-pack $plugin $zip | Out-Host
Test-BuildCommand
$version = (Get-Content -LiteralPath $plugin -Raw -Encoding UTF8 | ConvertFrom-Json).version
Copy-Item -LiteralPath $zip -Destination (Join-Path $dest "isle.mijia-$version.zip") -Force
$icon = (Resolve-Path bridge/icon.png).Path
& $py -m PyInstaller --noconfirm --clean --noupx --windowed --onefile --name MijiaBridge --icon $icon --add-data "$icon;." --workpath _work/build --specpath _work --distpath $dest --hidden-import pystray._win32 --collect-data tzdata bridge/main.py
Test-BuildCommand
$resultFile = "_work/smoke-$([guid]::NewGuid().ToString('N')).txt"
$proc = Start-Process -FilePath (Join-Path $dest 'MijiaBridge.exe') -ArgumentList "--self-test $resultFile" -WindowStyle Hidden -PassThru
if (-not $proc.WaitForExit(45000)) { throw 'EXE smoke test timed out' }
if ($proc.ExitCode -ne 0 -or (Get-Content -LiteralPath $resultFile -Raw) -ne 'OK') { throw 'EXE smoke test failed' }
Write-Host 'EXE self-test OK'
if (-not (Test-Path _work/wheels/mijiaapi-5.0.0-py3-none-any.whl)) {
    & $py -m pip download --no-deps --only-binary=:all: -d _work/wheels mijiaAPI==5.0.0
    Test-BuildCommand
}
& $py tools/package_release.py $dest
Test-BuildCommand
