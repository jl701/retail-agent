param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $ProjectRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.11+ is required; pass its real executable with -Python.' }
}
$ProjectPython = Join-Path $ProjectRoot '.venv/Scripts/python.exe'
& $ProjectPython -m ensurepip --upgrade
if ($LASTEXITCODE -ne 0) { throw 'ensurepip failed' }
if (-not (Test-Path -LiteralPath 'runtime/upstream/qwen-agent/.git')) {
    git -c core.longpaths=true clone --filter=blob:none --no-checkout https://github.com/QwenLM/Qwen-Agent.git runtime/upstream/qwen-agent
    if ($LASTEXITCODE -ne 0) { throw 'Qwen-Agent source download failed' }
}
git -C runtime/upstream/qwen-agent -c core.longpaths=true checkout 31a4d36d123688581a9e9744427272b33ce940e0
if ($LASTEXITCODE -ne 0) { throw 'Pinned Qwen-Agent checkout failed' }
& $ProjectPython -m pip install --disable-pip-version-check --cache-dir .uv-cache/pip -r requirements-live.lock ./runtime/upstream/qwen-agent
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
& $ProjectPython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Dependency consistency check failed' }
Write-Output 'Installed pinned dependencies. Run RetailAgent from this source directory. No API request was sent.'
