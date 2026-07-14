# Builds the patched r6-dissect ground-truth generator.
# Patch (2 edits): unknown operator Role() returns "" instead of panicking;
# deriveTeamRoles skips empty roles. Upstream panics on every new-season
# operator (24/30 of our matches on stock v0.24.0).
$ErrorActionPreference = "Stop"

# Environment accommodation: winget-installed Go is not yet on PATH in a
# freshly-opened shell (PATH is only updated for new sessions after a
# machine-wide broadcast that doesn't always reach this shell). Prepend the
# known install location so `go` resolves without requiring the user to open
# a new terminal.
$env:Path = "C:\Program Files\Go\bin;" + $env:Path

$src = Join-Path $PSScriptRoot "r6-dissect-src"
$pinned = "e6c2ca80f7f895e320ca0f8ded0f30136888ffac"

if (-not (Test-Path $src)) {
    git clone https://github.com/redraskal/r6-dissect $src
}
git -C $src checkout $pinned

# Patch 1: operator_roles.go — panic -> empty sentinel
$roles = Join-Path $src "dissect\operator_roles.go"
(Get-Content $roles -Raw) -replace
  'panic\(fmt\.Sprintf\("role unknown for operator ID %d", i\)\)',
  'return TeamRole("")' | Set-Content $roles -Encoding utf8
# drop the now-unused fmt import if the compiler complains (see step notes)

# Patch 2: header.go deriveTeamRoles — skip unknown roles
$header = Join-Path $src "dissect\header.go"
(Get-Content $header -Raw) -replace
  'role := p\.Operator\.Role\(\)',
  "role := p.Operator.Role()`n`t`tif role == `"`" {`n`t`t`tcontinue`n`t`t}" |
  Set-Content $header -Encoding utf8

Push-Location $src
go build -o (Join-Path $PSScriptRoot "r6-dissect-patched.exe") .
Pop-Location
Write-Host "built tools/r6-dissect-patched.exe from $pinned (patched)"
