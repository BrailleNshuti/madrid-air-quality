# PowerShell 7.x, Docker Desktop Linux containers. Disposable unique project only.
param([switch]$FreshBuild)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'Use PowerShell 7 (pwsh) for this integration test.' }
$PSNativeCommandUseErrorActionPreference = $false
Push-Location $PSScriptRoot
$project = 'madrid-recovery-' + (New-Guid).ToString('N').Substring(0,8)
$runner = "$project-loader"
function Compose {
    param([string[]]$Arguments, [int]$Expected = 0)
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $output = @(& docker compose -p $project @Arguments 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $previous }
    if ($code -ne $Expected) {
        throw "Unexpected exit code $code (expected $Expected): $Arguments`n$($output -join "`n")"
    }
    $output
}
function App {
    param([string[]]$Arguments, [int]$Expected = 0)
    Compose -Arguments (@('run','--rm','-T','--no-deps','app') + $Arguments) -Expected $Expected
}
function Refused {
    param([string[]]$Arguments, [string]$Reason)
    $output = (App -Arguments $Arguments -Expected 2) -join "`n"
    if (!$output.Contains($Reason)) { throw "Expected exact refusal '$Reason', got: $output" }
    Write-Output "REFUSAL PASS: $Reason"
}
function Wait-For {
    param([scriptblock]$Condition, [string]$Failure)
    $until = (Get-Date).AddSeconds(75)
    do {
        if (& $Condition) { return }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $until)
    throw $Failure
}
try {
    Write-Output "Project: $project; PowerShell: $($PSVersionTable.PSVersion)"
    & docker version --format '{{.Server.Version}}'
    & docker compose version
    if ($FreshBuild) { Compose @('build','--no-cache','app') } else { Compose @('build','app') }
    & docker image inspect "$project-app" --format '{{.Id}}'
    if ($LASTEXITCODE -ne 0) { throw 'Built app image identity unavailable' }
    Compose @('up','-d','--wait','mongo')
    Compose @('run','--rm','-T','--no-deps','--entrypoint','python','app','--version')
    Compose @('run','--rm','-T','--no-deps','--entrypoint','python','app','-m','pip','freeze')
    Compose @('run','--rm','-T','--no-deps','--entrypoint','python','app','-m','unittest','-v')
    App @('demo-sensor')
    App @('demo-sensor')
    App @('load','--crash-after','2') 73
    $count = App @('count') | Where-Object { $_ -match '^\d+$' } | Select-Object -Last 1
    if ($count -ne '4000') { throw 'Expected exactly 4000 committed slots' }
    Refused @('report') 'No matching completed import'
    App @('load')
    App @('load')
    App @('audit')
    App @('load','--crash-after','1') 73
    Refused @('report') 'No matching completed import'
    Compose @('run','-d','--no-deps','--name',$runner,'app','load','--pause-after','1')
    Wait-For {
        & docker exec $runner test -f /locks/paused
        $LASTEXITCODE -eq 0
    } 'Loader did not reach its outage barrier'
    Refused @('report') 'Import or report in progress'
    Compose @('stop','mongo')
    & docker exec $runner touch /locks/resume
    if ($LASTEXITCODE -ne 0) { throw 'Failed to release outage barrier' }
    Wait-For {
        (& docker logs $runner 2>&1 | Out-String) -match 'MongoDB unavailable'
    } 'Loader did not observe the database outage'
    Compose @('up','-d','--wait','mongo')
    $until = (Get-Date).AddMinutes(5)
    while ((& docker inspect --format '{{.State.Running}}' $runner) -eq 'true') {
        if ((Get-Date) -gt $until) { throw 'Loader did not finish after MongoDB restart' }
        Start-Sleep -Seconds 2
    }
    & docker logs $runner
    if ((& docker inspect --format '{{.State.ExitCode}}' $runner) -ne '0') {
        throw 'Loader failed after MongoDB restart'
    }
    App @('audit')
    # Corrupt exactly one known test row in this disposable database, never a live store.
    $before = Compose @('exec','-T','mongo','mongosh','--quiet','--eval','const d=db.getSiblingDB("madrid");const r=d.slots.findOne({metric:8,flag:"V"});print(JSON.stringify({_id:r._id,value:r.value,station:r.station}));') |
        Where-Object { $_ -match '^\{' } | Select-Object -Last 1 | ConvertFrom-Json
    $id = $before._id | ConvertTo-Json -Compress
    $value = $before.value | ConvertTo-Json -Compress
    $station = $before.station | ConvertTo-Json -Compress
    function Mutate-One {
        param([string]$Update)
        $changed = Compose @('exec','-T','mongo','mongosh','--quiet','--eval',('db.getSiblingDB("madrid").slots.updateOne({_id:'+$id+'},'+$Update+').modifiedCount')) |
            Where-Object { $_ -match '^\d+$' } | Select-Object -Last 1
        if ($changed -ne '1') { throw 'Expected to change exactly one test row' }
    }
    Mutate-One '{$set:{value:"99999"}}'
    Refused @('report') 'Readback differs at'
    Refused @('audit') 'Audit differs at'
    Mutate-One '{$set:{value:"abc"}}'
    Refused @('report') 'Readback differs at'
    Refused @('audit') 'Audit differs at'
    Mutate-One ('{$set:{value:'+$value+'}}')
    Mutate-One '{$unset:{station:""}}'
    Refused @('report') 'Readback differs at'
    Refused @('audit') 'Audit document shape differs at'
    Mutate-One ('{$set:{station:'+$station+'}}')
    Write-Output 'TAMPER PASS: numeric, nonnumeric and missing field; each refused by report and audit.'
    # The full-data loader must independently reject an unexpected stored slot.
    $stray = 'recovery-test-stray-' + (New-Guid).ToString('N')
    $strayId = $stray | ConvertTo-Json -Compress
    $insert = Compose @('exec','-T','mongo','mongosh','--quiet','--eval',('const d=db.getSiblingDB("madrid");const r=d.slots.findOne({metric:8,flag:"V"});r._id='+$strayId+';print(d.slots.insertOne(r).acknowledged);'))
    if ('true' -notin $insert) { throw 'Failed to insert the unique stray test slot' }
    Refused @('load') ('Readback differs at '+$stray)
    Refused @('report') 'No matching completed import'
    $count = App @('count') | Where-Object { $_ -match '^\d+$' } | Select-Object -Last 1
    if ($count -ne '558529') { throw 'Expected the original slots plus one retained stray' }
    $removed = Compose @('exec','-T','mongo','mongosh','--quiet','--eval',('db.getSiblingDB("madrid").slots.deleteOne({_id:'+$strayId+'}).deletedCount')) |
        Where-Object { $_ -match '^\d+$' } | Select-Object -Last 1
    if ($removed -ne '1') { throw 'Expected to remove only the unique stray test slot' }
    App @('load')
    Write-Output 'STRAY PASS: exact load refusal, retained row, controlled test removal and complete replay.'
    # Run the actual strengthened report entry point and verify its complete result.
    $lines = @(App @('report'))
    $start = [Array]::IndexOf($lines, '[')
    $end = [Array]::LastIndexOf($lines, ']')
    if ($start -lt 0 -or $end -le $start) { throw 'Report did not return JSON' }
    $report = ConvertFrom-Json -InputObject ($lines[$start..$end] -join "`n")
    if (@($report).Count -ne 4368 -or @($report | Where-Object status -eq 'ok').Count -ne 4347 -or @($report | Where-Object status -eq 'insufficient').Count -ne 18 -or @($report | Where-Object status -eq 'absent').Count -ne 3) { throw 'Report daily status counts differ' }
    Write-Output 'REPORT PASS: 4368 station-days, 4347 ok, 18 insufficient, 3 absent'
    App @('audit')
    Write-Output 'RECOVERY PASS: fresh crash, replay twice, warm crash, database outage, distinct lock/state refusal, numeric/nonnumeric/missing-field tamper rejection, stray load rejection/replay and verified report.'
}
finally {
    & docker rm -f $runner 2>$null | Out-Null
    & docker compose -p $project down -v --remove-orphans --rmi local
    $cleanupCode = $LASTEXITCODE
    Pop-Location
    if ($cleanupCode -ne 0) { throw 'Unique test project cleanup failed' }
}
