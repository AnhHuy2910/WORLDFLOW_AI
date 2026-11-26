# Run curated PostgreSQL Phase 6 and consent/API regression groups.
# No URL, username, or password is written to output or a file.
# The DATABASE_URL is used by the test fixture's URL-only guard and application
# engine construction. API tests override get_db with the fixture engine. The
# script never opens a connection using DATABASE_URL; only the exact test URL
# receives a read-only preflight connection and fixture connections.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repoRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repoRoot '.venv-model-v2\Scripts\python.exe'
$expectedDatabase = 'wordflow_phase5_test'
$securePassword = $null
$passwordBstr = [IntPtr]::Zero
$plainPassword = $null
$encodedPassword = $null
$encodedUsername = $null
$username = $null
$authority = $null
$sourceUrl = $null
$testUrl = $null
$overallExit = 0
$environmentNames = @(
    'DATABASE_URL',
    'TEST_DATABASE_URL',
    'PYTHONDONTWRITEBYTECODE',
    'PYTEST_DISABLE_PLUGIN_AUTOLOAD'
)
$initialEnvironment = @{}
foreach ($name in $environmentNames) {
    $initialValue = Get-Item -Path "Env:$name" -ErrorAction SilentlyContinue
    $initialEnvironment[$name] = [pscustomobject]@{
        Exists = ($null -ne $initialValue)
        Value = if ($null -ne $initialValue) { [string]$initialValue.Value } else { $null }
    }
}

function Write-SanitizedLine {
    param([AllowNull()][object]$Line)
    $safeText = [string]$Line
    foreach ($sensitive in @(
        $script:sourceUrl,
        $script:testUrl,
        $script:plainPassword,
        $script:encodedPassword,
        $script:username,
        $script:encodedUsername
    )) {
        if (-not [string]::IsNullOrEmpty($sensitive)) {
            $safeText = $safeText.Replace($sensitive, '[REDACTED]')
        }
    }
    Write-Host $safeText
}

function Invoke-PytestGroup {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string[]]$TestPaths
    )

    Write-Host "`n=== $Name ==="
    $pytestArgs = @('-m', 'pytest', '-q', '-p', 'no:cacheprovider') + $TestPaths
    $output = & $script:python @pytestArgs 2>&1
    $groupExit = $LASTEXITCODE
    foreach ($line in $output) { Write-SanitizedLine $line }

    $summary = ($output | ForEach-Object { [string]$_ } |
        Where-Object { $_ -match '\b(in\s+[0-9.]+s|no tests ran|passed|failed|error)' } |
        Select-Object -Last 1)
    $counts = @{}
    foreach ($kind in @('passed', 'failed', 'errors', 'skipped', 'warnings', 'xfailed', 'xpassed')) {
        $pattern = if ($kind -eq 'errors') { '(?<count>\d+)\s+errors?\b' } else { "(?<count>\d+)\s+$kind\b" }
        $match = [regex]::Match([string]$summary, $pattern)
        $counts[$kind] = if ($match.Success) { $match.Groups['count'].Value } else { '0' }
    }
    if (-not $summary) { $summary = 'pytest summary unavailable' }
    Write-Host ("GROUP_RESULT name={0}; passed={1}; failed={2}; errors={3}; skipped={4}; warnings={5}; exit_code={6}" -f `
        $Name, $counts.passed, $counts.failed, $counts.errors, $counts.skipped, $counts.warnings, $groupExit)
    Write-Host "GROUP_SUMMARY $summary"
    return $groupExit
}

try {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw 'Required interpreter .venv-model-v2 is missing.'
    }
    $confirmation = Read-Host "Confirm $expectedDatabase is still reserved exclusively for disposable tests; type its exact name"
    if ($confirmation -cne $expectedDatabase) {
        throw 'Test-database reservation was not confirmed; no connection was made.'
    }

    $username = Read-Host 'PostgreSQL test role username'
    if ([string]::IsNullOrWhiteSpace($username)) { throw 'A non-empty test role username is required.' }
    $securePassword = Read-Host 'PostgreSQL test role password' -AsSecureString
    if ($securePassword.Length -eq 0) { throw 'A non-empty test role password is required.' }

    $passwordBstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordBstr)
    $encodedUsername = [Uri]::EscapeDataString($username)
    $encodedPassword = [Uri]::EscapeDataString($plainPassword)
    $authority = "${encodedUsername}:${encodedPassword}@127.0.0.1:5432"
    $sourceUrl = "postgresql+psycopg://phase6_guard:invalid@127.0.0.1:5432/wordflow_source_guard_only"
    $testUrl = "postgresql+psycopg://${authority}/${expectedDatabase}"

    # Values exist only in this PowerShell process and child processes. The
    # fixture reads these explicit variables and never reads .env.
    $env:DATABASE_URL = $sourceUrl
    $env:TEST_DATABASE_URL = $testUrl
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'

    Push-Location $repoRoot
    try {
        $preflight = @'
import os
import sys
from pathlib import Path
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path.cwd() / "tests"))
from postgres_safety import validate_test_database_environment

try:
    url = validate_test_database_environment(os.environ)
    if url.drivername != "postgresql+psycopg":
        raise ValueError
    if url.database != "wordflow_phase5_test":
        raise ValueError
    if (url.host or "").lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError
    if (url.port or 5432) != 5432:
        raise ValueError
    engine = create_engine(
        url,
        connect_args={"options": "-cdefault_transaction_read_only=on"},
        hide_parameters=True,
    )
    try:
        with engine.connect() as connection:
            actual_database = connection.scalar(text("SELECT current_database()"))
            can_create_schema = connection.scalar(text(
                "SELECT has_database_privilege(current_user, current_database(), 'CREATE')"
            ))
        if actual_database != "wordflow_phase5_test" or not can_create_schema:
            raise ValueError
    finally:
        engine.dispose()
except Exception:
    print("PREFLIGHT_FAILED: target identity, local endpoint, or schema-creation privilege was not verified")
    raise SystemExit(2)

print("PREFLIGHT_PASS: database=wordflow_phase5_test; host=local; port=5432; CREATE_privilege=true")
'@
        $preflightOutput = $preflight | & $python -
        $preflightExit = $LASTEXITCODE
        foreach ($line in $preflightOutput) { Write-Host $line }
        if ($preflightExit -ne 0) { throw 'PostgreSQL read-only preflight failed; pytest and migrations were not started.' }

        $groups = @(
            [pscustomobject]@{
                Name = 'Phase 6 PostgreSQL integration'
                Paths = @('tests/test_real_personalization_postgres.py')
            },
            [pscustomobject]@{
                Name = 'Phase 5 consent/privacy PostgreSQL regression'
                Paths = @('tests/test_consent_governance.py', 'tests/test_privacy.py', 'tests/test_consent_migrations.py')
            },
            [pscustomobject]@{
                Name = 'API, Hint, personalization, lazy-loading and rules regression'
                Paths = @('tests/test_api.py', 'tests/test_hint_personalization.py', 'tests/test_personalization_lazy.py', 'tests/test_rules.py', 'tests/test_consent_service_unit.py', 'tests/test_evidence_service_unit.py')
            }
        )

        foreach ($group in $groups) {
            $groupExit = Invoke-PytestGroup -Name $group.Name -TestPaths $group.Paths
            if ($groupExit -ne 0) { $overallExit = 1 }
        }
    }
    finally {
        Pop-Location
    }
}
catch {
    Write-Host ("STOPPED: {0}" -f $_.Exception.Message)
    if ($overallExit -eq 0) { $overallExit = 2 }
}
finally {
    foreach ($name in $environmentNames) {
        $original = $initialEnvironment[$name]
        if ($original.Exists) {
            Set-Item -Path "Env:$name" -Value $original.Value
        }
        else {
            Remove-Item -Path "Env:$name" -ErrorAction SilentlyContinue
        }
    }
    $plainPassword = $null
    $encodedPassword = $null
    $encodedUsername = $null
    $username = $null
    $authority = $null
    $sourceUrl = $null
    $testUrl = $null
    if ($passwordBstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordBstr)
        $passwordBstr = [IntPtr]::Zero
    }
    if ($securePassword) { $securePassword.Dispose() }
}

# This exit runs only after the finally block has restored the caller's process
# environment and released the SecureString backing buffer.
exit $overallExit

