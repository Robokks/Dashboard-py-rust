$ErrorActionPreference = 'Stop'
$setupName = if ($env:DASHBOARD_QA_DEMO_EDITION -eq 'true') { 'Dashboard-Demo-Setup.exe' } else { 'Dashboard-Setup.exe' }
$setup = (Resolve-Path "dist/installer/$setupName").Path
$install = Join-Path $env:RUNNER_TEMP 'DashboardSimulator-install'
$data = Join-Path $env:RUNNER_TEMP 'dashboard-upgrade-data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
$sentinel = Join-Path $data 'preserve.json'
'{"preserve":true}' | Set-Content $sentinel
$env:DASHBOARD_DATA = $data
function Install-Candidate {
    $setupArgs = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="{0}"' -f $install
    $p = Start-Process -FilePath $setup -ArgumentList $setupArgs -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Installer failed $($p.ExitCode)" }
}
function Test-Candidate([string]$name) {
    $result = Join-Path (Resolve-Path qa-results).Path "$name.json"
    $exe = Join-Path $install 'Dashboard.exe'
    $testArgs = '--self-test "{0}"' -f $result
    $p = Start-Process -FilePath $exe -ArgumentList $testArgs -Wait -PassThru
    if ($p.ExitCode -ne 0 -or -not (Test-Path $result)) { throw "Installed EXE self-test failed" }
    $report = Get-Content $result -Raw | ConvertFrom-Json
    if (-not $report.ok -or $report.ipc -ne 'grpc') { throw "Invalid packaged self-test report" }
}
Install-Candidate
Test-Candidate 'installed-first'
$updaterPath = Join-Path $install 'SoftwareUpdater/SoftwareUpdater.exe'
if (!(Test-Path -LiteralPath $updaterPath)) { throw 'Standalone updater executable missing' }
if ($env:DASHBOARD_SKIP_GUI -ne 'true') {
    $updater = Start-Process -FilePath $updaterPath -ArgumentList '--self-test' -Wait -PassThru
    if ($updater.ExitCode -ne 0) { throw 'Standalone updater self-test failed' }
}
Install-Candidate
Test-Candidate 'installed-upgrade'
if ((Get-Content $sentinel -Raw).Trim() -ne '{"preserve":true}') { throw 'Project data changed during upgrade' }
$p = Start-Process -FilePath (Join-Path $install 'unins000.exe') -ArgumentList '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru
if ($p.ExitCode -ne 0 -or -not (Test-Path $sentinel)) { throw 'Uninstall failed or project data removed' }
