# Windows PowerShell 5.1 and PowerShell 7 native process support.
# Capture stdout/stderr separately: native stderr is not a PowerShell failure.
function ConvertTo-PublicationArgument {
    param([AllowEmptyString()][string]$Value)
    $taskEscaped = [regex]::Replace($Value, '(\\*)"', '$1$1\"')
    $taskEscaped = [regex]::Replace($taskEscaped, '(\\+)$', '$1$1')
    return '"' + $taskEscaped + '"'
}

function Invoke-PublicationNative {
    param([string]$Command, [string[]]$Arguments = @())
    $taskExecutable = Get-Command -Name $Command -CommandType Application -ErrorAction Stop | Select-Object -First 1
    $taskStart = New-Object System.Diagnostics.ProcessStartInfo
    $taskStart.FileName = $taskExecutable.Source
    $taskStart.Arguments = (($Arguments | ForEach-Object { ConvertTo-PublicationArgument $_ }) -join ' ')
    $taskStart.WorkingDirectory = (Get-Location).ProviderPath
    $taskStart.UseShellExecute = $false
    $taskStart.CreateNoWindow = $true
    $taskStart.RedirectStandardOutput = $true
    $taskStart.RedirectStandardError = $true
    $taskStart.RedirectStandardInput = $true
    $taskStart.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $taskStart.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $taskProcess = New-Object System.Diagnostics.Process
    $taskProcess.StartInfo = $taskStart
    try {
        [void]$taskProcess.Start()
        $taskProcess.StandardInput.Close()
        # Drain both pipes concurrently so a verbose command cannot deadlock.
        $taskStdout = $taskProcess.StandardOutput.ReadToEndAsync()
        $taskStderr = $taskProcess.StandardError.ReadToEndAsync()
        $taskProcess.WaitForExit()
        return [pscustomobject]@{
            ExitCode = $taskProcess.ExitCode
            Stdout = $taskStdout.GetAwaiter().GetResult()
            Stderr = $taskStderr.GetAwaiter().GetResult()
        }
    } finally {
        $taskProcess.Dispose()
    }
}

function Get-PublicationOutput {
    param($Result)
    if ($Result.ExitCode -ne 0) {
        throw "Native command failed (exit $($Result.ExitCode)): $($Result.Stderr.Trim())"
    }
    return $Result.Stdout.TrimEnd([char[]]"`r`n")
}

function Test-GitHubNotFound {
    param($Result)
    if ($Result.ExitCode -eq 0) { return $false }
    if ($Result.Stderr -match '\(HTTP 404\)') { return $true }
    try {
        $taskErrorBody = $Result.Stdout | ConvertFrom-Json -ErrorAction Stop
        if ($null -ne $taskErrorBody -and $null -ne $taskErrorBody.PSObject.Properties['status']) {
            return [string]$taskErrorBody.status -eq '404'
        }
    } catch {
        # Non-JSON transport errors are not evidence that a resource is absent.
    }
    return $false
}
