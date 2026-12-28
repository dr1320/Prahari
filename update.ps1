<#
.SYNOPSIS
    Update Prahari on Windows: back up, download, upgrade the database, start.

.DESCRIPTION
    Run it from the Prahari folder, or double-click update.cmd:

        .\update.cmd

    `docker compose pull` and `up -d` alone start the new program on the old
    database, and the console then fails on tables that do not exist. This does
    what `make upgrade` does on Linux and macOS, which Windows has no `make` for:

        1. Checks that Docker answers, the disk has room, the settings are there
           and no other program uses Prahari's ports.
        2. Gets the new release files.
        3. Downloads the new images.
        4. Backs up the database to the backups folder and reads the backup back.
        5. Upgrades the database.
        6. Starts Prahari and waits until it works.
        7. Removes the images of earlier Prahari versions.

    Until step 5 nothing that is running has been changed. Running it again
    after a failure is safe.

.PARAMETER MinFreeGB
    How much free space the Windows drive must have. Default: 15.

.PARAMETER MovePorts
    Move Prahari's parts off ports that other programs use. Needs Python.

.PARAMETER NoFetch
    Do not get new release files. Use the ones in this folder.

.NOTES
    Exit codes: 0 updated, 1 something has to be fixed first and nothing was
    changed, 2 the database upgrade failed, 3 updated but not every part runs.
#>
[CmdletBinding()]
param(
    [ValidateRange(1, 1000)]
    [int]$MinFreeGB = 15,
    [switch]$MovePorts,
    [switch]$NoFetch
)

# Native programs write progress to stderr, which Windows PowerShell 5.1 turns
# into terminating errors under 'Stop'. Exit codes are checked instead.
$ErrorActionPreference = 'Continue'
$PSNativeCommandUseErrorActionPreference = $false
Set-Location -LiteralPath $PSScriptRoot

function Write-Step { param([string]$Msg) Write-Host ''; Write-Host "==> $Msg" -ForegroundColor Cyan }
function Write-Ok   { param([string]$Msg) Write-Host "    $Msg" -ForegroundColor Green }
function Write-Note { param([string]$Msg) Write-Host "    $Msg" -ForegroundColor Yellow }

function Stop-Update {
    param([string]$Problem, [string[]]$Fix = @(), [int]$Code = 1)
    Write-Host ''
    Write-Host "STOPPED: $Problem" -ForegroundColor Red
    foreach ($line in $Fix) { Write-Host "    $line" }
    if ($Code -eq 1) { Write-Host '    Nothing that was running has been changed.' }
    exit $Code
}

# A port that was taken when Prahari was installed is moved by this second file.
function Get-Compose {
    $list = @('compose')
    if (Test-Path -LiteralPath 'docker-compose.ports.yml') {
        $list += @('-f', 'docker-compose.yml', '-f', 'docker-compose.ports.yml')
    }
    # The full setup has more parts. Leaving them out would keep them on the old
    # version, and switch off the event lake that `up-full` switches on.
    if ($script:full) { $list += @('--profile', 'full') }
    return $list
}
$full = $false
$compose = @(Get-Compose)

function Get-EnvSetting {
    param([string]$Name)
    $line = Get-Content -LiteralPath '.env' -ErrorAction SilentlyContinue |
        Where-Object { $_ -match "^$Name=" } | Select-Object -Last 1
    if ([string]::IsNullOrWhiteSpace($line)) { return '' }
    return $line.Substring($Name.Length + 1).Trim().Trim('"').Trim("'")
}

# The database upgrades a list of files holds, by name.
function Get-SqlName {
    param([object[]]$Lines)
    return @($Lines | ForEach-Object { "$_".Trim() } | Where-Object { $_ -match '^[\w.-]+\.sql$' } | Sort-Object -Unique)
}

function Invoke-Sql {
    param([string]$Query)
    return @(& docker @compose exec -T postgres psql -h 127.0.0.1 -U prahari -d prahari -tAc $Query 2>$null)
}

# ── 1. Before anything changes ─────────────────────────────────────────────

Write-Step 'Checking this computer'

if (-not (Test-Path -LiteralPath 'docker-compose.yml')) {
    Stop-Update 'This is not the Prahari folder.' @('Run update.cmd from the folder Prahari was installed in.')
}
if (-not (Test-Path -LiteralPath '.env')) {
    Stop-Update 'The settings file .env is missing.' @(
        'It holds the passwords and the key that opens your saved connections.',
        'Put it back from your copy. Do not create a new one.')
}
if (-not (Get-EnvSetting 'PRAHARI_CREDENTIAL_KEY')) {
    Stop-Update 'PRAHARI_CREDENTIAL_KEY is empty in .env.' @(
        'Without it a backup cannot give you your saved connections back.', 'Put the value back from your copy of .env.')
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-Update 'Docker is not installed, or this window does not find it.' @('Start Docker Desktop, then open a new window.')
}
& docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Stop-Update 'Docker is not answering.' @(
        'Start Docker Desktop and wait until it says Engine running, then try again.',
        'If it is already open: quit it, run  wsl --shutdown  and start it again.',
        'Do not choose Reset to factory defaults or Clean / Purge data. Those delete your data.')
}
Write-Ok 'Docker answers.'

# Docker Desktop keeps its data in the user's profile, which need not be on the
# drive this folder is on.
$places = @((Get-Location).Path)
if ($env:LOCALAPPDATA) { $places += $env:LOCALAPPDATA }
foreach ($root in @($places | ForEach-Object { [IO.Path]::GetPathRoot($_) } | Sort-Object -Unique)) {
    $free = [math]::Floor(([IO.DriveInfo]$root).AvailableFreeSpace / 1GB)
    if ($free -lt $MinFreeGB) {
        Stop-Update "$root has $free GB free. An update needs about $MinFreeGB GB." @(
            'Free some space: Settings, System, Storage, Temporary files.',
            'A full disk stops Docker, and Prahari with it.',
            "To go on anyway:  .\update.cmd -MinFreeGB $([math]::Max(1, $free))")
    }
    Write-Ok "$root has $free GB free."
}

if (@(& docker @compose --profile full ps -a --format '{{.Service}}' 2>$null) -contains 'ueba') {
    Write-Ok 'The full setup is installed.'
    $full = $true
    $env:PRAHARI_LAKE_WRITER_ENABLED = 'true'
    $env:PRAHARI_GRAPH_ENABLED = 'true'
    $compose = @(Get-Compose)
}

# A port that another program holds stops Prahari from starting, and compose only
# says so at the end. The separate Ollama app is the usual one.
function Get-BusyPort {
    $config = (& docker @compose config --format json 2>$null) -join "`n"
    if (-not $config) { return @() }
    try { $services = ($config | ConvertFrom-Json).services } catch { return @() }
    $mine = @(& docker @compose ps -a --format '{{.Name}}' 2>$null)
    # Which container publishes which port, Prahari's own and others.
    $published = @{}
    foreach ($line in @(& docker ps --format '{{.Names}}|{{.Ports}}' 2>$null)) {
        $part = "$line".Split('|', 2)
        if ($part.Count -lt 2) { continue }
        foreach ($match in [regex]::Matches($part[1], ':(\d+)->')) { $published[[int]$match.Groups[1].Value] = $part[0] }
    }
    $listening = @([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners())
    $busy = @()
    foreach ($service in $services.PSObject.Properties) {
        foreach ($entry in @($service.Value.ports)) {
            if (-not $entry -or -not $entry.published) { continue }
            $port = [int]$entry.published
            # Somebody on another address of this computer is not in the way.
            $address = "$($entry.host_ip)"
            $inTheWay = @($listening | Where-Object {
                $_.Port -eq $port -and ($address -in @('', '0.0.0.0') -or "$($_.Address)" -in @('0.0.0.0', '::', $address)) })
            if ($inTheWay.Count -eq 0) { continue }
            $holder = $published[$port]
            if ($holder -and $mine -contains $holder) { continue }
            if (-not $holder -and (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue)) {
                $owner = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
                if ($owner) { $holder = (Get-Process -Id $owner.OwningProcess -ErrorAction SilentlyContinue).ProcessName }
                # Docker itself, letting go of a container that has just stopped.
                if ($holder -in @('com.docker.backend', 'wslrelay', 'vpnkit')) { continue }
            }
            if (-not $holder) { $holder = 'another program' }
            $busy += "Port $port, which Prahari needs for $($service.Name), is used by $holder."
        }
    }
    return $busy
}
$busy = @(Get-BusyPort)
if ($busy.Count -gt 0 -and $MovePorts) {
    $python = @('py', 'python', 'python3') | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue } | Select-Object -First 1
    if (-not $python) { Stop-Update 'Moving ports needs Python, which is not installed.' $busy }
    & $python scripts/resolve_port_conflicts.py
    if ($LASTEXITCODE -ne 0) { Stop-Update 'The ports could not be moved.' $busy }
    $compose = @(Get-Compose)
    $busy = @(Get-BusyPort)
}
if ($busy.Count -gt 0) {
    Stop-Update 'Another program uses a port that Prahari needs.' ($busy + @(
        'Close that program, and if it starts with Windows, turn that off: Settings, Apps, Startup.',
        'Then run this again. To keep it and give Prahari another port:  .\update.cmd -MovePorts'))
}
Write-Ok 'The ports are free.'

# ── 2. The release files ───────────────────────────────────────────────────

if (-not $NoFetch -and (Test-Path -LiteralPath '.git')) {
    Write-Step 'Getting the new release files'
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Stop-Update 'Git is not installed, or this window does not find it.'
    }
    $before = & git rev-parse HEAD
    & git pull --ff-only
    if ($LASTEXITCODE -ne 0) {
        Stop-Update 'The new release files could not be fetched.' @(
            'Read the message from git above. If files in this folder were edited, git names them.',
            'Your settings in .env are not affected.')
    }
    if ((& git rev-parse HEAD) -ne $before) {
        # This script may be one of the files that changed.
        & (Join-Path $PSScriptRoot 'update.ps1') -MinFreeGB $MinFreeGB -MovePorts:$MovePorts -NoFetch
        exit $LASTEXITCODE
    }
    Write-Ok 'The files are up to date.'
}
$version = if (Test-Path -LiteralPath 'VERSION') { (Get-Content -LiteralPath 'VERSION' -TotalCount 1).Trim() } else { 'unknown' }

# ── 3. The images ──────────────────────────────────────────────────────────

$policy = if ($env:PRAHARI_PULL_POLICY) { $env:PRAHARI_PULL_POLICY } else { Get-EnvSetting 'PRAHARI_PULL_POLICY' }
if ($policy -eq 'never') {
    Write-Step 'Using the images on this computer (PRAHARI_PULL_POLICY=never)'
} else {
    Write-Step "Downloading Prahari $version. This can take a while."
    & docker @compose pull
    if ($LASTEXITCODE -ne 0) {
        Stop-Update 'The download did not finish.' @(
            'Check the internet connection and the free space on the drive, then run this again.',
            'It goes on where it stopped.')
    }
}

# A release's files can be here before its images are published. The program
# would then start without knowing the newest tables.
$wanted = Get-SqlName (Get-ChildItem -LiteralPath 'services/api/migrations' -Filter '*.sql' | ForEach-Object { $_.Name })
$listed = & docker @compose run --rm --no-deps -T api ls migrations 2>$null
$shipped = Get-SqlName $listed
$different = @(Compare-Object -ReferenceObject $wanted -DifferenceObject $shipped)
if ($wanted.Count -eq 0 -or $shipped.Count -eq 0 -or $different.Count -gt 0) {
    Stop-Update 'The downloaded images and the files in this folder are from different versions.' @(
        'If a release was published in the last hour, wait until its images are ready and run this again.',
        'If PRAHARI_VERSION is set in .env, it has to name the same release as these files.')
}

# ── 4. The backup ──────────────────────────────────────────────────────────

Write-Step 'Backing up the database'
& docker @compose up -d --no-recreate postgres
$ready = $false
for ($i = 0; $i -lt 60 -and -not $ready; $i++) {
    $ready = (Invoke-Sql 'SELECT 1') -contains '1'
    if (-not $ready) { Start-Sleep -Seconds 2 }
}
if (-not $ready) {
    Stop-Update 'The database did not start.' @('Look at  docker compose logs postgres --tail 30')
}

New-Item -ItemType Directory -Force -Path 'backups' | Out-Null
$name = "before-$version-$((Get-Date).ToString('yyyyMMdd-HHmmss')).dump"
$inside = "/tmp/$name"
$backup = Join-Path (Join-Path (Get-Location).Path 'backups') $name
& docker @compose exec -T postgres pg_dump -U prahari -d prahari -Fc -f $inside
$made = $LASTEXITCODE -eq 0
if ($made) {
    # A dump cut short by a full disk still leaves a file. Its list of contents
    # is at the front, so it is read to the end, into nothing.
    & docker @compose exec -T postgres pg_restore -f /dev/null $inside
    $made = $LASTEXITCODE -eq 0
}
if ($made) {
    & docker @compose cp "postgres:$inside" $backup
    $made = $LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $backup) -and (Get-Item -LiteralPath $backup).Length -gt 0
}
& docker @compose exec -T postgres rm -f $inside
if (-not $made) {
    Remove-Item -LiteralPath $backup -Force -ErrorAction SilentlyContinue
    Stop-Update 'The backup failed, so the database was left alone.' @('Check the free space on the drive, then run this again.')
}
Write-Ok "Saved $backup"
Write-Note 'It holds your alerts, users and settings. Keep it private, and keep a copy of .env with it.'

# ── 5. The database ────────────────────────────────────────────────────────

Write-Step 'Upgrading the database'
$recover = @(
    "Your data is safe in $backup",
    'Do not delete anything. Run this again, and if it fails in the same place, keep the text above to ask for help.')
& docker @compose run --rm --no-deps -T -e PRAHARI_MIGRATIONS_STRICT=1 api python -m app.scripts.run_migrations
if ($LASTEXITCODE -ne 0) { Stop-Update 'The database upgrade failed.' $recover 2 }
$applied = Get-SqlName (Invoke-Sql 'SELECT name FROM prahari_schema_migrations')
$missing = @($wanted | Where-Object { $applied -notcontains $_ })
if ($missing.Count -gt 0) { Stop-Update "The database is still missing: $($missing -join ', ')" $recover 2 }
Write-Ok 'The database matches this version.'

# ── 6. Start ───────────────────────────────────────────────────────────────

Write-Step 'Starting Prahari'
& docker @compose up -d
$started = $LASTEXITCODE -eq 0
# Compose does not notice that the contents of a mounted settings file changed.
& docker @compose up -d --no-deps --force-recreate litellm
if (-not $started) {
    Stop-Update 'Some parts did not start.' @('Look at  docker compose ps -a', 'The database is already upgraded. Run this again.') 3
}

# Without the local AI model triage falls back to rules, and everything else runs.
$optional = @('ollama', 'ollama-pull', 'litellm')
$broken = @(); $waiting = @('Prahari'); $stuck = 0
for ($i = 0; $i -lt 100 -and $waiting.Count -gt 0 -and $stuck -lt 40; $i++) {
    if ($i -gt 0) { Start-Sleep -Seconds 3 }
    $broken = @(); $waiting = @(); $seen = 0
    foreach ($line in @(& docker @compose ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' 2>$null)) {
        $part = "$line".Trim().Split('|')
        if ($part.Count -lt 4) { continue }
        $seen++
        # A one-time task that finished reports 'exited' with code 0.
        $dead = ($part[1] -eq 'exited' -and $part[3] -ne '0') -or $part[1] -in @('dead', 'restarting') -or $part[2] -eq 'unhealthy'
        if ($optional -contains $part[0]) { continue }
        if ($dead) { $broken += $part[0] } elseif ($part[2] -eq 'starting') { $waiting += $part[0] }
    }
    if ($seen -eq 0) { $waiting = @('Prahari') }
    # A part may restart once or twice while what it needs comes up. Two minutes
    # with nothing else left to wait for is not that.
    $stuck = if ($broken.Count -gt 0 -and $waiting.Count -eq 0) { $stuck + 1 } else { 0 }
    $waiting += $broken
}
if ($waiting.Count -gt 0) {
    $names = @($waiting | Sort-Object -Unique)
    Stop-Update "These parts are not running: $($names -join ', ')" (@(
        $names | ForEach-Object { "Look at  docker compose logs $_ --tail 40" }) + 'The database is already upgraded.') 3
}

# ── 7. Room for the next one ───────────────────────────────────────────────

# Only images that no container uses, that no tag names any more, and that carry
# Prahari's own description. Other projects' images are not touched.
& docker image prune -f --filter 'label=org.opencontainers.image.description=Prahari - Self-hosted AI Security Operations Center' | Out-Null

$url = Get-EnvSetting 'PRAHARI_CONSOLE_URL'
if (-not $url) { $url = 'http://localhost:3000' }
Write-Host ''
Write-Host "Prahari $version is running: $url" -ForegroundColor Green
Write-Host '    Refresh the page with Ctrl+F5. Delete older files in the backups folder when you no longer need them.'
exit 0
