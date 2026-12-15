#Requires -Version 5.1
<#
.SYNOPSIS
    Run the read-only game update check once, or manage its per-user schedule.
.EXAMPLE
    .\pob_ai\scripts\run_update_check_batch.ps1 -Game poe2 -NoNetwork
.EXAMPLE
    .\pob_ai\scripts\run_update_check_batch.ps1 -RegisterTask -IntervalHours 6 -DeltaOnly -Notify
.NOTES
    Use -Status to inspect the task and -UnregisterTask to remove it.
    One-shot runs return the checker's exit code (0 clear, 1 error, 2 attention).
#>
[CmdletBinding(DefaultParameterSetName = 'Run', PositionalBinding = $false)]
param(
    [Parameter(ParameterSetName = 'Run')]
    [Parameter(ParameterSetName = 'Register')]
    [ValidateSet('poe1', 'poe2', 'all')]
    [string]$Game = 'all',
    [Parameter(ParameterSetName = 'Run')]
    [Parameter(ParameterSetName = 'Register')]
    [switch]$NoNetwork,
    [Parameter(ParameterSetName = 'Run')]
    [Parameter(ParameterSetName = 'Register')]
    [switch]$DeltaOnly,
    [Parameter(ParameterSetName = 'Run')]
    [Parameter(ParameterSetName = 'Register')]
    [switch]$Notify,
    [Parameter(ParameterSetName = 'Run')]
    [Parameter(ParameterSetName = 'Register')]
    [switch]$Json,
    [Parameter(ParameterSetName = 'Register')]
    [ValidateRange(1, 744)]
    [int]$IntervalHours = 6,
    [Parameter(Mandatory, ParameterSetName = 'Register')]
    [switch]$RegisterTask,
    [Parameter(Mandatory, ParameterSetName = 'Unregister')]
    [switch]$UnregisterTask,
    [Parameter(Mandatory, ParameterSetName = 'Status')]
    [switch]$Status
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$outputDir = Join-Path $repoRoot 'pob_ai\out\update_watch'
$checker = 'pob_ai/scripts/watch_game_updates.py'
$Game = $Game.ToLowerInvariant()

if (($PSCmdlet.ParameterSetName -eq 'Run' -or $RegisterTask) -and
    -not (Test-Path -LiteralPath (Join-Path $repoRoot $checker) -PathType Leaf)) {
    throw "업데이트 점검 스크립트가 없습니다. $checker"
}

if ($PSCmdlet.ParameterSetName -ne 'Run') {
    $taskName = 'POB_AI_UpdateWatch'
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $exe = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
    $prefix = "-NoProfile -NonInteractive -WindowStyle Hidden -File `"$PSCommandPath`" -Game "
    $task = $null
    try {
        $task = Get-ScheduledTask -TaskPath '\' -TaskName $taskName
    } catch {
        if ($_.FullyQualifiedErrorId -notlike 'CmdletizationQuery_NotFound*') { throw }
    }

    if ($task) {
        $pattern = '^' + [regex]::Escape($prefix) + '(poe1|poe2|all)( -NoNetwork)?( -DeltaOnly)?( -Notify)?( -Json)?$'
        # Task Scheduler can return a SID, a qualified account or just a local name.
        $owner = $task.Principal.UserId
        if ($owner -notlike 'S-1-*') {
            $owner = [Security.Principal.NTAccount]::new($owner).Translate([Security.Principal.SecurityIdentifier]).Value
        }
        if ($owner -ne $identity.User.Value -or
            $task.Principal.LogonType -ne 'Interactive' -or $task.Principal.RunLevel -ne 'Limited' -or
            $task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $exe -or
            $task.Actions[0].WorkingDirectory -ne $repoRoot -or $task.Actions[0].Arguments -notmatch $pattern) {
            throw "$taskName 작업의 계정 또는 실행 명령이 일치하지 않습니다. 기존 작업을 변경하지 않습니다."
        }
    }

    if ($RegisterTask) {
        # Require the INTERACTIVE group in the caller's access token.
        if ($identity.Groups.Value -notcontains 'S-1-5-4') {
            throw '로그인한 사용자 계정에서만 예약 작업을 등록할 수 있습니다.'
        }
        $arguments = $prefix + $Game
        if ($NoNetwork) { $arguments += ' -NoNetwork' }
        if ($DeltaOnly) { $arguments += ' -DeltaOnly' }
        if ($Notify) { $arguments += ' -Notify' }
        if ($Json) { $arguments += ' -Json' }
        $definition = @{
            TaskName = $taskName
            TaskPath = '\'
            Action = New-ScheduledTaskAction -Execute $exe -Argument $arguments -WorkingDirectory $repoRoot
            Principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
            Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Hours $IntervalHours)
            Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable
        }
        Register-ScheduledTask @definition -Force:([bool]$task) | Out-Null
        Write-Output "$taskName 등록 완료 ($IntervalHours 시간 간격)"
    } elseif (-not $task) {
        Write-Output "$taskName 미등록"
    } elseif ($UnregisterTask) {
        Unregister-ScheduledTask -InputObject $task -Confirm:$false
        Write-Output "$taskName 등록 해제 완료"
    } elseif ($Status) {
        $info = Get-ScheduledTaskInfo -InputObject $task
        [pscustomobject]@{
            TaskName = $taskName
            State = $task.State
            Interval = $task.Triggers[0].Repetition.Interval
            LastRunTime = $info.LastRunTime
            LastTaskResult = $info.LastTaskResult
            NextRunTime = $info.NextRunTime
        }
    }
    exit 0
}

$utf8 = [Text.UTF8Encoding]::new($false)
$start = [Diagnostics.ProcessStartInfo]::new()
$start.FileName = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$start.WorkingDirectory = $repoRoot
$start.Arguments = "-B $checker --game $Game"
if ($NoNetwork) { $start.Arguments += ' --no-network' }
if ($DeltaOnly) { $start.Arguments += ' --delta-only' }
if ($Json) { $start.Arguments += ' --json' }
$start.UseShellExecute = $false
$start.CreateNoWindow = $true
$start.EnvironmentVariables['PYTHONUTF8'] = '1'
$start.EnvironmentVariables['PYTHONIOENCODING'] = 'utf-8'
$start.RedirectStandardOutput = $start.RedirectStandardError = $true
$start.StandardOutputEncoding = $start.StandardErrorEncoding = $utf8
$process = [Diagnostics.Process]::Start($start)
try {
    # Read both pipes concurrently so a long diagnostic cannot block stdout.
    $stdout = $process.StandardOutput.ReadToEndAsync()
    $stderr = $process.StandardError.ReadToEndAsync()
    $process.WaitForExit()
    $code = $process.ExitCode
    $summary = $stdout.GetAwaiter().GetResult().TrimEnd()
    $diagnostic = $stderr.GetAwaiter().GetResult().TrimEnd()
} finally {
    $process.Dispose()
}
if ($summary) { Write-Output $summary }
if ($diagnostic) { [Console]::Error.WriteLine($diagnostic) }

try {
    [void][IO.Directory]::CreateDirectory($outputDir)
    $log = Join-Path $outputDir 'update_check.log'
    $header = "[$(Get-Date -Format o)] game=$Game exit=$code"
    $entry = "$header`r`n$summary`r`n$diagnostic`r`n"
    if ($utf8.GetByteCount($entry) -gt 1MB) {
        $entry = "$header (output exceeds 1 MiB, see latest_report.json)`r`n"
    }
    if ([IO.File]::Exists($log) -and (Get-Item -LiteralPath $log).Length + $utf8.GetByteCount($entry) -gt 1MB) {
        Move-Item -LiteralPath $log -Destination "$log.1" -Force
    }
    [IO.File]::AppendAllText($log, $entry, $utf8)
} catch {
    [Console]::Error.WriteLine("점검 로그 기록 실패. $_")
}

if ($Notify -and $code -eq 2) {
    try {
        $message = if ($Json) { "업데이트 확인 필요 ($Game)" } else { $summary.Substring(0, [Math]::Min(350, $summary.Length)) }
        $shell = New-Object -ComObject WScript.Shell
        [void]$shell.Popup("$message`n$outputDir\latest_report.md", 15, 'POB AI', 64)
    } catch {
        [Console]::Error.WriteLine("업데이트 알림 실패. $_")
    }
}
exit $code
