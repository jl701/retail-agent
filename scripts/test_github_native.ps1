# Offline regression checks. No GitHub calls, model loading, or training.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'github_native.ps1')

function Assert-PublicationTest {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

# Exercise actual native exits using read-only Git commands. No generated child
# PowerShell scripts or execution-policy changes are needed for these checks.
$taskValue = 'path with spaces\trailing\ and "quoted" ' + [char]0x4e2d + '\'
$taskGood = Invoke-PublicationNative -Command git -Arguments @('-c', ('publication.test=' + $taskValue), 'config', '--get', 'publication.test')
Assert-PublicationTest ($taskGood.ExitCode -eq 0) "Successful native exit was lost (exit $($taskGood.ExitCode)): $($taskGood.Stderr)"
Assert-PublicationTest ($taskGood.Stderr -eq '') 'stderr was not captured separately.'
Assert-PublicationTest ((Get-PublicationOutput $taskGood) -ceq $taskValue) 'Unicode or native argument quoting was corrupted.'

$taskMissing = Invoke-PublicationNative -Command git -Arguments @('rev-parse', '--verify', ('refs/heads/publication-missing-' + [guid]::NewGuid().ToString('N')))
Assert-PublicationTest ($taskMissing.ExitCode -ne 0) 'Expected native nonzero exit was not captured.'
Assert-PublicationTest ($taskMissing.Stderr.Length -gt 0) 'Native failure stderr was lost.'
$taskRaised = $false
try { Get-PublicationOutput $taskMissing | Out-Null } catch { $taskRaised = $_.Exception.Message -like 'Native command failed (exit *' }
Assert-PublicationTest $taskRaised 'Required native failures must still stop publication.'

foreach ($taskError in @('gh: Requires authentication (HTTP 401)', 'gh: Forbidden (HTTP 403)', 'gh: Internal Server Error (HTTP 500)', 'connection timed out')) {
    $taskFailure = [pscustomobject]@{ExitCode=1; Stdout=''; Stderr=$taskError}
    Assert-PublicationTest (-not (Test-GitHubNotFound $taskFailure)) 'An auth/server/transport failure was mistaken for a missing repository.'
}
$taskJson404 = [pscustomobject]@{ExitCode=1; Stdout='{"status":"404"}'; Stderr=''}
Assert-PublicationTest (Test-GitHubNotFound $taskJson404) 'JSON HTTP status was not recognized.'
$taskStderr404 = [pscustomobject]@{ExitCode=1; Stdout=''; Stderr='gh: Not Found (HTTP 404)'}
Assert-PublicationTest (Test-GitHubNotFound $taskStderr404) 'Expected 404 did not reach the creation branch.'
Assert-PublicationTest (-not (Test-GitHubNotFound $taskGood)) 'A successful command was classified as missing.'
$taskProgress = [pscustomobject]@{ExitCode=0; Stdout='{"value":"ok"}'; Stderr='progress is not a failure'}
Assert-PublicationTest (((Get-PublicationOutput $taskProgress | ConvertFrom-Json).value) -eq 'ok') 'Successful stdout must remain parseable when stderr contains progress.'
Write-Output (ConvertTo-Json -Compress @{powershell=$PSVersionTable.PSVersion.ToString(); checks=14; result='passed'; network_calls=0; gpu_tasks=0})
