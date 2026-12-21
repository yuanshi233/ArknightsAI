$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run uv sync --locked first.' }
& $python -m PyInstaller --noconfirm --clean --onedir --name arknights-core --distpath (Join-Path $repo 'apps/desktop/src-tauri/resources/core-build') --workpath (Join-Path $repo 'build/pyinstaller') --specpath (Join-Path $repo 'build') (Join-Path $repo 'src/arknights_ai/sidecar.py')
exit $LASTEXITCODE
