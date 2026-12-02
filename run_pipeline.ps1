<#
.SYNOPSIS
  my-crawler pipeline: (Maps discovery) -> merge/de-dupe -> enrich websites -> clean emails -> Excel packs -> (drafts)

.EXAMPLE
  .\run_pipeline.ps1 -Demo                                   # offline demo on fictional sites
  .\run_pipeline.ps1 -InputCsv "C:\My Data\companies.csv" -Name MyLeads
  .\run_pipeline.ps1 -Mode maps -Queries my_queries.txt -ScraperExe "C:\Tools\google-maps-scraper.exe" -Name MyLeads

  Output: output\<Name>\<Name>.csv/.xlsx, output\<Name>\packs\, output\<Name>\messages\ (with -Messages).
  Exit code is non-zero when any step fails.
#>
[CmdletBinding()]
param(
    [ValidateSet("csv", "maps")][string]$Mode = "maps",
    [string]$Country = "US",
    [string]$Search,
    [string]$InputCsv,
    [string]$Queries,
    [string]$ScraperExe = $env:GMAPS_SCRAPER_EXE,
    [string]$Name = "Leads",
    [string]$OutDir,
    [int]$Limit = 200,
    [int]$Concurrency = 3,
    [int]$Depth = 1,
    [ValidateSet("auto", "off")][string]$Browser = "auto",
    [switch]$NoMx,
    [switch]$Messages,
    [int]$MessageCount = 20,
    [switch]$Demo
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
function Get-FullPath([string]$p) { $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($p) }

if ($Name -notmatch '^[A-Za-z0-9_\-]+$') { Write-Host "ERROR: -Name may only contain letters, digits, - and _" -ForegroundColor Red; exit 2 }
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $py)) {
    Write-Host "ERROR: virtual environment not found at $py" -ForegroundColor Red
    Write-Host "Set it up first (from the project folder):"
    Write-Host "  py -3.12 -m venv .venv"
    Write-Host "  .venv\Scripts\python.exe -m pip install -r requirements.txt"
    exit 3
}
if ($InputCsv -and -not $PSBoundParameters.ContainsKey("Mode")) { $Mode = "csv" }
if ($Search -and $Queries) { Write-Host "ERROR: Choose -Search or -Queries"; exit 2 }
if (($Mode -eq "maps" -and $InputCsv) -or (($Mode -eq "csv" -or $Demo) -and ($Search -or $Queries))) { Write-Host "ERROR: Conflicting input modes"; exit 2 }
$InputCsv = if ($InputCsv) { Get-FullPath $InputCsv } else { Join-Path $root "examples\companies.csv" }
$Queries = if ($Queries) { Get-FullPath $Queries } else { Join-Path $root "examples\queries.txt" }
$OutDir = if ($OutDir) { Get-FullPath $OutDir } else { Join-Path $root "output" }
if ($Demo) { $Mode = "csv"; $InputCsv = Join-Path $root "examples\companies.csv"; $NoMx = $true; if ($Name -eq "Leads") { $Name = "Demo" } }

$run = Join-Path $OutDir $Name
$work = Join-Path $run "work"
New-Item -ItemType Directory -Force -Path $work | Out-Null
$env:PYTHONIOENCODING = "utf-8"

function Invoke-Step([string]$Label, [string[]]$ArgList) {
    Write-Host "== $Label" -ForegroundColor Cyan
    & $py @ArgList
    if ($LASTEXITCODE -ne 0) { $script:code = $LASTEXITCODE; throw "step '$Label' failed (exit $LASTEXITCODE)" }
}

$code = 0
$server = $null
$previousCountry = $env:CRAWLER_COUNTRY
try {
    $env:CRAWLER_COUNTRY = if ($Demo) { "IN" } else { $Country }
    if ($Demo) {
        $l = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0); $l.Start(); $port = $l.LocalEndpoint.Port; $l.Stop()
        $server = Start-Process -FilePath $py -ArgumentList @("`"$(Join-Path $root 'demo_server.py')`"", "--port", $port) -PassThru -WindowStyle Hidden
        $ready = $false
        foreach ($i in 1..50) {
            try { $c = [Net.Sockets.TcpClient]::new("127.0.0.1", $port); $c.Close(); $ready = $true; break } catch { Start-Sleep -Milliseconds 100 }
        }
        if (-not $ready) { $code = 5; throw "demo server did not start" }
        $env:HTTP_PROXY = "http://127.0.0.1:$port"; $env:HTTPS_PROXY = "http://127.0.0.1:$port"; $env:NO_PROXY = "127.0.0.1,localhost"
        Write-Host "Demo: fictional sites served locally through http://127.0.0.1:$port (no internet needed)"
    }

    if ($Mode -eq "maps") {
        $exe = $null
        if ($ScraperExe) {
            $exe = Get-FullPath $ScraperExe
            if (-not (Test-Path -LiteralPath $exe)) { $exe = $null; $missing = "file not found: $ScraperExe" }
        } else {
            $local = Join-Path $root "tools\google-maps-scraper.exe"
            if (Test-Path -LiteralPath $local) { $exe = $local }
            else { $cmd = Get-Command "google-maps-scraper.exe" -ErrorAction SilentlyContinue; if ($cmd) { $exe = $cmd.Source } }
            $missing = "google-maps-scraper.exe not found in tools\ or on PATH"
        }
        if (-not $exe) {
            Write-Host "ERROR: Maps mode needs the google-maps-scraper executable ($missing)." -ForegroundColor Red
            Write-Host "  1. Download the Windows build (file ending in windows-amd64.exe) from"
            Write-Host "     https://github.com/gosom/google-maps-scraper/releases"
            Write-Host "  2. Save it as tools\google-maps-scraper.exe in this folder, or pass -ScraperExe <path>"
            Write-Host "     (or set the GMAPS_SCRAPER_EXE environment variable)."
            Write-Host "  The CSV mode needs no scraper:  .\run_pipeline.ps1 -InputCsv your_companies.csv"
            $code = 2; throw "scraper missing"
        }
        if (-not $Search -and -not (Test-Path -LiteralPath $Queries)) { $code = 2; throw "query file not found: $Queries" }
        $scoped = Join-Path $work "maps_queries.txt"
        $queryArgs = @((Join-Path $root "markets.py"), "--country", $Country, "--out", $scoped)
        if ($Search) { $queryArgs += @("--search", $Search) } else { $queryArgs += @("--queries", $Queries) }
        Invoke-Step "prepare country-specific searches" $queryArgs
        $Queries = $scoped
        $raw = Join-Path $work "maps_raw.csv"
        Remove-Item -LiteralPath $raw -ErrorAction SilentlyContinue
        Write-Host "== Google Maps discovery ($exe)" -ForegroundColor Cyan
        $env:DISABLE_TELEMETRY = "1"
        & $exe -input $Queries -results $raw -depth $Depth -c 2 -exit-on-inactivity 3m
        if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE; throw "google-maps-scraper failed (exit $LASTEXITCODE)" }
        $leads = Join-Path $work "maps_leads.csv"
        Invoke-Step "convert Maps results" @((Join-Path $root "convert_gosom.py"), "leads", $raw, $leads, "--queries", $Queries)
        $InputCsv = $leads
    }
    elseif (-not (Test-Path -LiteralPath $InputCsv)) { $code = 2; throw "input CSV not found: $InputCsv" }

    $merged = Join-Path $work "merged.csv"
    $master = Join-Path $run $Name
    Invoke-Step "merge and de-duplicate" @((Join-Path $root "merge.py"), $merged, $InputCsv)
    $enrichArgs = @((Join-Path $root "enrich.py"), $merged, $master, "--limit", $Limit, "--concurrency", $Concurrency, "--browser", $Browser)
    if ($NoMx) { $enrichArgs += "--no-mx" }
    Invoke-Step "enrich websites" $enrichArgs
    $cleanArgs = @((Join-Path $root "clean.py"), "$master.csv")
    if ($NoMx) { $cleanArgs += "--no-mx" }
    Invoke-Step "clean emails" $cleanArgs
    Invoke-Step "build Excel packs" @((Join-Path $root "make_packs.py"), "$master.csv", "--out", (Join-Path $run "packs"), "--name", $Name)
    if ($Messages) {
        Invoke-Step "write message drafts (not sent)" @((Join-Path $root "make_messages.py"), "$master.csv", "--count", $MessageCount,
            "--out", (Join-Path $run "messages"), "--do-not-contact", (Join-Path $root "do_not_contact.csv"), "--tracker", (Join-Path $root "tracker.csv"))
    }
    Write-Host "DONE. Results in $run" -ForegroundColor Green
}
catch {
    if ($code -eq 0) { $code = 1 }
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
}
finally {
    $env:CRAWLER_COUNTRY = $previousCountry
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
    if ($Demo) { Remove-Item Env:HTTP_PROXY, Env:HTTPS_PROXY, Env:NO_PROXY -ErrorAction SilentlyContinue }
}
exit $code
