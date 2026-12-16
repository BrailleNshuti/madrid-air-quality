$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
$project = 'madrid-recovery-' + (New-Guid).ToString('N').Substring(0,8)
$runner = "$project-loader"
function Compose {
    param([string[]]$Arguments, [int]$Expected = 0)
    $output = & docker compose -p $project @Arguments
    if ($LASTEXITCODE -ne $Expected) {
        throw "Unexpected exit code $LASTEXITCODE (expected $Expected): $Arguments"
    }
    $output
}
function App {
    param([string[]]$Arguments, [int]$Expected = 0)
    Compose -Arguments (@('run','--rm','-T','app') + $Arguments) -Expected $Expected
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
    Compose @('build','app')
    Compose @('up','-d','--wait','mongo')
    Compose @('run','--rm','-T','--entrypoint','python','app','-m','unittest','-v')
    App @('load','--crash-after','2') 73
    if ([int](App @('count')) -ne 4000) { throw 'Expected exactly 4000 committed slots' }
    App @('report') 2
    App @('load')
    App @('load')
    App @('audit')
    App @('load','--crash-after','1') 73
    App @('report') 2
    Compose @('run','-d','--name',$runner,'app','load','--pause-after','1')
    Wait-For {
        & docker exec $runner test -f /locks/paused
        $LASTEXITCODE -eq 0
    } 'Loader did not reach its outage barrier'
    App @('report') 2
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
    Write-Output 'RECOVERY PASS: fresh crash, replay twice, warm crash, database outage.'
}
finally {
    & docker rm -f $runner 2>$null | Out-Null
    & docker compose -p $project down -v
    Pop-Location
}
