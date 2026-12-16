param(
    [Parameter(Mandatory=$true)][string]$Patch,
    [Parameter(Mandatory=$true)][string]$Target
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$root = [IO.Path]::GetFullPath($Target).TrimEnd('\')
$locks = [Collections.Generic.List[System.Threading.Mutex]]::new()
$attempted = [Collections.Generic.List[string]]::new()
$zip = $null
$stage = $null
$backup = $null
$old = @{}
$new = @{}
$exitCode = 1

function Assert-NoLink([string]$path) {
    $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    if ($null -ne $item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Reparse point not supported: $path"
    }
}

function Assert-Path([string]$name) {
    if ([string]::IsNullOrWhiteSpace($name) -or $name.Contains('\') -or $name.StartsWith('/')) { throw "Invalid patch path: $name" }
    foreach ($part in $name.Split('/')) {
        if (!$part -or $part -eq '.' -or $part -eq '..' -or $part -match '[<>:"|?*\x00-\x1f]' -or $part -match '[ .]$' -or $part -match '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$') {
            throw "Invalid patch path: $name"
        }
    }
    if ($name -cnotmatch '^(Dashboard\.exe|(?:ReportViewer/ReportViewer|DataViewer/DataViewer|UserManager/UserManager|SoftwareUpdater/SoftwareUpdater)\.exe|icons/backup\.ico|(?:ReportViewer/|DataViewer/|UserManager/|SoftwareUpdater/)?_internal/.+)$') {
        throw "Path outside managed application files: $name"
    }
}

function Safe-Path([string]$name) {
    Assert-Path $name
    $p = $root
    foreach ($part in $name.Split('/')) {
        $p = Join-Path $p $part
        Assert-NoLink $p
    }
    return $p
}

function Hash-File([string]$path) {
    # Work with Windows PowerShell even when Get-FileHash is unavailable.
    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [System.IO.File]::OpenRead($path)
        try {
            $digest = $algorithm.ComputeHash($stream)
            return [System.BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant()
        }
        finally { $stream.Dispose() }
    }
    finally { $algorithm.Dispose() }
}

function Get-Inventory($entries) {
    $map = @{}
    foreach ($e in @($entries)) {
        $name = [string]$e.path
        Assert-Path $name
        if ($name -match "/config/demo-license-public\.pem$") { throw "Demo edition file is not permitted." }
        if ([string]$e.sha256 -cnotmatch '^[0-9a-f]{64}$' -or $map.ContainsKey($name)) { throw "Invalid or duplicate SHA-256 entry: $name" }
        $map.Add($name,[string]$e.sha256)
    }
    foreach ($required in @('Dashboard.exe','ReportViewer/ReportViewer.exe','DataViewer/DataViewer.exe','UserManager/UserManager.exe')) {
        if (!$map.ContainsKey($required)) { throw "Incomplete Dashboard package: $required" }
    }
    return $map
}

function Assert-Hash([string]$path,[string]$expected) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf) -or (Hash-File $path) -cne $expected) { throw "File missing or SHA-256 mismatch: $path" }
}

function Make-Parent([string]$path) {
    $parent = Split-Path -Parent $path
    [void][IO.Directory]::CreateDirectory($parent)
}

try {
    if (!(Test-Path -LiteralPath $root -PathType Container)) { throw "Installation folder not found: $root" }
    $p = Get-Item -LiteralPath $root -Force
    while ($null -ne $p) { Assert-NoLink $p.FullName; $p = $p.Parent }
    if (Test-Path -LiteralPath (Join-Path $root '_internal\config\demo-license-public.pem')) { throw 'Production patch cannot update the demo edition.' }
    $running = @(Get-Process -Name Dashboard,DashboardSimulator,ReportViewer,DataViewer,UserManager,SoftwareUpdater,dashboard-core -ErrorAction SilentlyContinue)
    if ($running.Count) { throw 'Close Dashboard and all viewers normally after ending the machine sequence. Do not force-stop the rig.' }
    foreach ($name in @('Local\DynaspedeDashboardSimulator','Local\Dynaspede_report_viewer','Local\Dynaspede_data_viewer','Local\Dynaspede_user_manager','Local\Dynaspede_backup_restore','Local\Dynaspede_software_updater')) {
        [bool]$created = $false
        $mutex = [System.Threading.Mutex]::new($true,$name,[ref]$created)
        if (!$created) { $mutex.Dispose(); throw "A Dashboard application is still open: $name" }
        $locks.Add($mutex)
    }

    $zip = [IO.Compression.ZipFile]::OpenRead([IO.Path]::GetFullPath($Patch))
    $entry = $zip.GetEntry('manifest.json')
    if ($null -eq $entry -or $entry.Length -gt 33554432) { throw 'Missing or oversized patch manifest.' }
    $reader = [IO.StreamReader]::new($entry.Open())
    try { $manifest = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
    if ($manifest.format -ne 1 -or $manifest.product -cne 'Dynaspede.Dashboard') { throw 'Unsupported patch format or product.' }
    $old = Get-Inventory $manifest.base
    $new = Get-Inventory $manifest.target
    $changed = @($new.Keys | Where-Object { !$old.ContainsKey($_) -or $old[$_] -cne $new[$_] } | Sort-Object)
    $removed = @($old.Keys | Where-Object { !$new.ContainsKey($_) } | Sort-Object)
    # Validate manifest lists and archive members, including duplicate names.
    if ($removed.Count) { throw "This updater does not allow deletion of package files." }
    $declaredChanged = @($manifest.changed | Sort-Object)
    $declaredRemoved = @($manifest.removed | Sort-Object)
    if (($changed -join '|') -cne ($declaredChanged -join '|') -or ($removed -join '|') -cne ($declaredRemoved -join '|')) { throw 'Manifest file lists do not match the SHA-256 inventories.' }
    $members = @{'manifest.json'=1}
    foreach ($name in $changed) { $members.Add("payload/$name",1) }
    if ($zip.Entries.Count -ne $members.Count) { throw 'Unexpected patch archive entries.' }
    foreach ($item in $zip.Entries) {
        if (!$members.ContainsKey($item.FullName)) { throw "Unexpected/duplicate archive entry: $($item.FullName)" }
        $members.Remove($item.FullName)
    }
    if ($members.Count) { throw 'Incomplete patch archive.' }

    Write-Host "Checking exact installed baseline ($($old.Count) files)..."
    foreach ($name in $old.Keys) { Assert-Hash (Safe-Path $name) $old[$name] }
    foreach ($name in $new.Keys) {
        if (!$old.ContainsKey($name) -and (Test-Path -LiteralPath (Safe-Path $name))) { throw "New package path already exists: $name" }
    }
    if (!$changed.Count -and !$removed.Count) { throw 'No changes in this patch.' }

    $token = [Guid]::NewGuid().ToString('N')
    $stage = Join-Path ([IO.Path]::GetTempPath()) "Dashboard-Patch-$token"
    $backup = Join-Path $env:LOCALAPPDATA "Dynaspede\PatchBackups\$token"
    [void][IO.Directory]::CreateDirectory($stage)
    [void][IO.Directory]::CreateDirectory($backup)
    # Extract only individually validated entries to a new staging directory.
    foreach ($name in $changed) {
        $entry = $zip.GetEntry("payload/$name")
        if ($null -eq $entry) { throw "Missing patch payload: $name" }
        $file = Join-Path $stage $name
        Make-Parent $file
        $src = $entry.Open()
        try { $dst = [IO.File]::Open($file,[IO.FileMode]::CreateNew); try { $src.CopyTo($dst) } finally { $dst.Dispose() } }
        finally { $src.Dispose() }
        Assert-Hash $file $new[$name]
    }
    foreach ($name in @($changed)+@($removed)) {
        if ($old.ContainsKey($name)) {
            $source = Safe-Path $name
            $copy = Join-Path $backup $name
            Make-Parent $copy
            [IO.File]::Copy($source,$copy,$false)
            Assert-Hash $copy $old[$name]
        }
    }
    # Recovery metadata stays outside the installation directory.
    [IO.File]::WriteAllText((Join-Path $backup 'patch-recovery.json'), ($manifest | ConvertTo-Json -Depth 8 -Compress))
    Write-Host "Applying $($changed.Count) changed/new application files..."
    foreach ($name in $changed) {
        $path = Safe-Path $name
        if ($old.ContainsKey($name)) { Assert-Hash $path $old[$name] }
        elseif (Test-Path -LiteralPath $path) { throw "Path appeared during update: $name" }
        Make-Parent $path
        $attempted.Add($name)
        [IO.File]::Copy((Join-Path $stage $name),$path,$true)
        Assert-Hash $path $new[$name]
    }
    foreach ($name in $new.Keys) { Assert-Hash (Safe-Path $name) $new[$name] }
    Write-Host "Patch verified. Backup: $backup"
    Write-Host 'Restart Dashboard manually and verify the production configuration before operation.'
    $exitCode = 0
}
catch {
    Write-Host "Patch failed: $($_.Exception.Message)" -ForegroundColor Red
    if ($attempted.Count) {
        Write-Host 'Restoring changed application files from backup...'
        $rollbackOK = $true
        for ($i=$attempted.Count-1;$i -ge 0;$i--) {
            $name = $attempted[$i]
            try {
                $path = Safe-Path $name
                if ($old.ContainsKey($name)) {
                    Make-Parent $path
                    [IO.File]::Copy((Join-Path $backup $name),$path,$true)
                    Assert-Hash $path $old[$name]
                } elseif (Test-Path -LiteralPath $path) { [IO.File]::Delete($path) }
            } catch { $rollbackOK=$false; Write-Host "Restore failed for ${name}: $($_.Exception.Message)" -ForegroundColor Red }
        }
        if ($rollbackOK) { Write-Host 'Original application files restored.' }
        else { Write-Host 'Do not start Dashboard. Manual recovery required.' -ForegroundColor Red }
        Write-Host "Recovery backup: $backup"
    }
}
finally {
    if ($null -ne $zip) { $zip.Dispose() }
    if ($null -ne $stage -and (Test-Path -LiteralPath $stage)) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
    foreach ($mutex in $locks) { $mutex.ReleaseMutex(); $mutex.Dispose() }
}
exit $exitCode
