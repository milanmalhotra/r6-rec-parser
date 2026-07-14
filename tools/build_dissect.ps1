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

# Patch 1 removes the only fmt.Sprintf call in operator_roles.go, which
# orphans the "fmt" import ("fmt" imported and not used) and makes `go build`
# fail on every clean clone. Drop the import here so the build is
# reproducible without a manual recovery step. Handles both the single-line
# `import "fmt"` form (current upstream) and a `"fmt"` line inside a
# parenthesized import block, in case upstream reshapes it later. Idempotent:
# neither pattern matches (no-op) if the import is already gone.
(Get-Content $roles -Raw) -replace
  '(?m)^import "fmt"\r?\n', '' -replace
  '(?m)^\s*"fmt"\r?\n', '' | Set-Content $roles -Encoding utf8

# Patch 2: header.go deriveTeamRoles — skip unknown roles
$header = Join-Path $src "dissect\header.go"
(Get-Content $header -Raw) -replace
  'role := p\.Operator\.Role\(\)',
  "role := p.Operator.Role()`n`t`tif role == `"`" {`n`t`t`tcontinue`n`t`t}" |
  Set-Content $header -Encoding utf8

$exe = Join-Path $PSScriptRoot "r6-dissect-patched.exe"
Push-Location $src
go build -o $exe .
$buildExitCode = $LASTEXITCODE
Pop-Location

# PowerShell 5.1's $ErrorActionPreference = "Stop" only converts terminating
# PowerShell errors to exceptions — it does NOT make a failing native command
# (like `go build`) stop the script or produce a non-zero exit here. Without
# this explicit check, a compile failure would fall through silently and the
# script would still print the "built" success message below.
if ($buildExitCode -ne 0) {
    throw "go build failed with exit code $buildExitCode"
}

# Belt-and-suspenders: confirm the exe actually landed on disk before
# declaring success, in case `go build` exits 0 but -o was misresolved.
if (-not (Test-Path $exe)) {
    throw "go build reported success (exit 0) but $exe was not created"
}

Write-Host "built tools/r6-dissect-patched.exe from $pinned (patched)"
