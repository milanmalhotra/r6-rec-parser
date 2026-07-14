# Regenerates eval/reference/<match-folder>.json for every Match-* folder
# under the roots in eval/roots.local.json. Folders the patched exe still
# cannot parse are reported and skipped (expected: ~1 deep parse failure).
$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$exe = Join-Path $PSScriptRoot "r6-dissect-patched.exe"
$refDir = Join-Path $repo "eval\reference"
New-Item -ItemType Directory -Force $refDir | Out-Null
$roots = (Get-Content (Join-Path $repo "eval\roots.local.json") -Raw | ConvertFrom-Json).roots
$ok = 0; $failed = @()
foreach ($root in $roots) {
    foreach ($m in Get-ChildItem $root -Directory -Filter "Match-*") {
        $out = Join-Path $refDir ($m.Name + ".json")
        & $exe $m.FullName -f json -o $out
        if ($LASTEXITCODE -eq 0) { $ok++ }
        else { $failed += $m.Name; if (Test-Path $out) { Remove-Item $out } }
    }
}
Write-Host "references written: $ok"
if ($failed.Count -gt 0) { Write-Host "FAILED ($($failed.Count)): $($failed -join ', ')" }
