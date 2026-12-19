# Developer-only code analysis; does not start the industrial dashboard.
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
cargo install --git https://github.com/rosshhun/graphy.git --rev 9713cd50d6f863d3524f524fe5e2c26dd614e0c8 graphy --no-default-features
if ($LASTEXITCODE -ne 0) { throw 'Graphy install failed' }
New-Item -Force -ItemType Directory qa-graphy | Out-Null
graphy analyze . --full
if ($LASTEXITCODE -ne 0) { throw 'Graphy indexing failed' }
graphy stats . | Set-Content -Encoding utf8 qa-graphy/stats.txt
if ($LASTEXITCODE -ne 0) { throw 'Graphy stats failed' }
graphy context-gen . --format md | Set-Content -Encoding utf8 qa-graphy/context.md
if ($LASTEXITCODE -ne 0) { throw 'Graphy context failed' }
graphy hotspots | Set-Content -Encoding utf8 qa-graphy/hotspots.txt
if ($LASTEXITCODE -ne 0) { throw 'Graphy hotspots failed' }
graphy dead-code . | Set-Content -Encoding utf8 qa-graphy/dead-code.txt
if ($LASTEXITCODE -ne 0) { throw 'Graphy dead code analysis failed' }
graphy taint | Set-Content -Encoding utf8 qa-graphy/taint.txt
if ($LASTEXITCODE -ne 0) { throw 'Graphy taint analysis failed' }
