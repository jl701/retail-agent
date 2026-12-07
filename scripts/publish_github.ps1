# Run in the user's ordinary PowerShell terminal. No training or API evaluation.
param([switch]$SkipModelAssets)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$taskRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $taskRoot
$taskRepository = 'jl701/retail-agent'
$taskRemote = 'https://github.com/jl701/retail-agent.git'
$taskTag = 'retailagent-rl-v1'
$taskDelivery = Join-Path $taskRoot 'runtime\rl\delivery\20261207_032511'
. (Join-Path $PSScriptRoot 'github_native.ps1')

function Invoke-Gh {
    Get-PublicationOutput (Invoke-PublicationNative -Command gh -Arguments $args)
}
function Invoke-Git {
    Get-PublicationOutput (Invoke-PublicationNative -Command git -Arguments $args)
}
function Invoke-AuthenticatedGit {
    # Per-command helper; does not replace the user's global credential settings.
    $taskGitArgs = @('-c', 'credential.helper=', '-c', 'credential.helper=!gh auth git-credential') + $args
    Get-PublicationOutput (Invoke-PublicationNative -Command git -Arguments $taskGitArgs)
}
function Get-GitHubResource {
    param([string]$Endpoint)
    $taskResponse = Invoke-PublicationNative -Command gh -Arguments @('api', $Endpoint)
    if (Test-GitHubNotFound $taskResponse) { return $null }
    Get-PublicationOutput $taskResponse
}
function Connect-GitHubInteractive {
    # Only the official login flow inherits the terminal for browser/device prompts.
    # These local preferences affect stderr handling, not security or execution policy.
    $ErrorActionPreference = 'Continue'
    $PSNativeCommandUseErrorActionPreference = $false
    & gh auth login --hostname github.com --git-protocol https --web
    if ($LASTEXITCODE -ne 0) { throw 'GitHub login failed. Publication has stopped.' }
}

$taskChanges = Invoke-Git status --porcelain
if ($taskChanges) { throw 'Commit or review local changes before publication.' }
$taskBranch = Invoke-Git branch --show-current
if ($taskBranch.Trim() -ne 'main') { throw 'Switch to the prepared main branch first.' }
Invoke-Git merge-base --is-ancestor a25d6f2cf1baf6698dfd1cf8fec48a06e24635cd main
$taskManifest = $null
if (-not $SkipModelAssets) {
    $taskManifest = Get-Content -LiteralPath (Join-Path $taskDelivery 'RELEASE_MANIFEST.json') -Raw | ConvertFrom-Json
    foreach ($taskAsset in $taskManifest.archives) {
        $taskAssetPath = Join-Path $taskDelivery ([IO.Path]::GetFileName($taskAsset.file))
        $taskHash = (Get-FileHash -LiteralPath $taskAssetPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($taskHash -ne $taskAsset.sha256) { throw "Archive hash mismatch: $taskAssetPath" }
    }
}

$taskAuth = Invoke-PublicationNative -Command gh -Arguments @('auth', 'status', '--hostname', 'github.com')
if ($taskAuth.ExitCode -ne 0) {
    Write-Host 'GitHub login is required. Complete the official browser authorization when prompted.'
    Connect-GitHubInteractive
}
$taskLogin = Invoke-Gh api user --jq .login
if ($taskLogin.Trim() -ne 'jl701') { throw "Expected GitHub account jl701, found $taskLogin. No repository was created." }

$taskRepoJson = Get-GitHubResource "repos/$taskRepository"
if ($null -eq $taskRepoJson) {
    Write-Host "Creating the public repository $taskRepository..."
    Invoke-Gh repo create $taskRepository --public --description 'Reliable retail agent with DAG execution, verifiable SFT/GRPO planner training, and reproducible evaluation.'
    $taskRepoJson = Invoke-Gh api "repos/$taskRepository"
}
$taskRepoInfo = $taskRepoJson | ConvertFrom-Json
if ($taskRepoInfo.full_name -ne $taskRepository -or $taskRepoInfo.private) { throw 'Repository identity or public visibility differs from the approved target.' }
$taskRemoteHead = Invoke-AuthenticatedGit ls-remote $taskRemote refs/heads/main
if ($taskRemoteHead) {
    $taskRemoteSha = ($taskRemoteHead -split '\s+')[0]
    Invoke-Git merge-base --is-ancestor $taskRemoteSha main
}
$taskRemotes = @(Invoke-Git remote)
if ('origin' -in ($taskRemotes -split '\r?\n')) {
    $taskOrigin = Invoke-Git remote get-url origin
    if ($taskOrigin.Trim() -ne $taskRemote) { throw 'An unrelated origin already exists; it was not replaced.' }
} else { Invoke-Git remote add origin $taskRemote }

Write-Host 'Uploading source and the five preserved branches...'
Invoke-AuthenticatedGit push --atomic --set-upstream origin main codex/retail-agent codex/retail-agent-v2 codex/retail-agent-v2-eval codex/retail-agent-rl
Invoke-Gh api --method PATCH "repos/$taskRepository" -f default_branch=main --silent
if (-not $SkipModelAssets) {
    $taskRelease = Get-GitHubResource "repos/$taskRepository/releases/tags/$taskTag"
    if ($null -eq $taskRelease) {
        Invoke-Gh release create $taskTag --repo $taskRepository --target main --title 'RetailAgent V2.1 and Planner SFT + GRPO' --notes-file (Join-Path $taskRoot 'docs\GITHUB_RELEASE_NOTES.md')
        $taskRelease = Invoke-Gh api "repos/$taskRepository/releases/tags/$taskTag"
    }
    $taskExisting = @((($taskRelease | ConvertFrom-Json).assets) | ForEach-Object { $_.name })
    $taskAssetNames = @($taskManifest.archives | ForEach-Object { [IO.Path]::GetFileName($_.file) }) + @('RELEASE_MANIFEST.json','ARCHIVE_VALIDATION.json')
    foreach ($taskAssetName in $taskAssetNames) {
        if ($taskAssetName -notin $taskExisting) {
            Write-Host "Uploading release asset: $taskAssetName"
            Invoke-Gh release upload $taskTag (Join-Path $taskDelivery $taskAssetName) --repo $taskRepository
        }
    }
}
Write-Host "Published: https://github.com/$taskRepository"
if (-not $SkipModelAssets) { Write-Host "Model assets: https://github.com/$taskRepository/releases/tag/$taskTag" }
