# Convert -> merge -> enrich -> clean -> packs, after the Maps scrape wrote data\mfr_raw.csv
# Usage: powershell -ExecutionPolicy Bypass -File run_pipeline.ps1 [-Name Leads] [-Queries examples\queries.txt]
param([string]$Name = "Leads", [string]$Queries = "examples\queries.txt")
$ErrorActionPreference = "Continue"
Set-Location "$PSScriptRoot"
$py = ".venv\Scripts\python.exe"
$env:CRAWL4AI_NO_CLOUD_NOTICE = "1"
New-Item -ItemType Directory -Force data, output | Out-Null

& $py convert_gosom.py mfr data\mfr_raw.csv $Queries data\mfr.csv
& $py merge.py data\all.csv data\mfr.csv
& $py enrich.py data\all.csv "output\$Name" --concurrency 3 *> output\enrich.log
& $py clean.py "output\$Name.csv"
& $py make_packs.py "output\$Name.csv"
"PIPELINE DONE"
