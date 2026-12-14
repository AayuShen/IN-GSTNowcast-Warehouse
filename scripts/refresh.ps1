# Refresh the warehouse after the GST project's monthly run.
# Usage (from the repo folder):  .\scripts\refresh.ps1            -> local DuckDB only
#                                 .\scripts\refresh.ps1 -Snowflake -> also Snowflake
param([switch]$Snowflake)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".venv\Scripts\python.exe"

& $py -m warehouse.load --backend duckdb
if ($LASTEXITCODE -ne 0) { throw "Local load failed a check. Nothing was sent to Snowflake." }
& $py -m warehouse.export --backend duckdb

if ($Snowflake) {
    & $py -m warehouse.load --backend snowflake
    if ($LASTEXITCODE -ne 0) { throw "Snowflake load failed a check." }
}
