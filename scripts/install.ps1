# One-time setup (Windows PowerShell): creates .venv, installs requirements and GeoPlots itself.
# This is the only step that uses the network; everything afterwards runs offline.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$check = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
$candidates = @(
    @{ exe = "py"; args = @("-3.13") }, @{ exe = "py"; args = @("-3.12") },
    @{ exe = "py"; args = @("-3.11") }, @{ exe = "py"; args = @("-3.10") },
    @{ exe = "python"; args = @() }, @{ exe = "python3"; args = @() }
)
$py = $null
foreach ($c in $candidates) {
    if (-not (Get-Command $c.exe -ErrorAction SilentlyContinue)) { continue }
    & $c.exe @($c.args + @("-c", $check)) 2>$null
    if ($LASTEXITCODE -eq 0) { $py = $c; break }
}
if (-not $py) { Write-Error "Python 3.10 or newer is required."; exit 1 }
Write-Host "Using $(& $py.exe @($py.args + @('--version')))"

if (-not (Test-Path ".venv")) { & $py.exe @($py.args + @("-m", "venv", ".venv")) }
$vpy = ".venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip
& $vpy -m pip install -r requirements.txt
& $vpy -m pip install -e .
& $vpy -m pip install pytest

Write-Host ""
Write-Host "Done. Try:"
Write-Host "  .venv\Scripts\python -m geoplots render configs\examples\india.toml"
Write-Host "  .venv\Scripts\python -m pytest -q"
