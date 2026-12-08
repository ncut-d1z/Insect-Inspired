[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('source','identities','register')][string]$Phase,
    [Parameter(Mandatory)][int]$First,
    [Parameter(Mandatory)][int]$Batches,
    [Parameter(Mandatory)][string]$VerificationRepository,
    [Parameter(Mandatory)][string]$Stage
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = git rev-parse --show-toplevel
Set-Location -LiteralPath $root
$publisher = Join-Path $PSScriptRoot 'Publish-Run13Batch.ps1'
$research = Join-Path $PSScriptRoot 'run14_recursive.py'
$ref = 'refs/verification/run14'
function Publish-Files([string[]]$Names,[string]$Note) {
    if ($Names.Count) {
        & $publisher -RunId RUN-0014 -VerificationRepository $VerificationRepository -Paths $Names -Message $Note
    }
}
function Check-Synchronization {
    if (Test-Path -LiteralPath '.git/RUN-0014-sync-halt') {throw 'Resolve the Git synchronization failure before resuming'}
}
$queueCount = (Get-Content -Raw -LiteralPath 'temp/runs/RUN-0014.json' | ConvertFrom-Json).queue_count
if ($First -lt 0 -or $First % 128 -or $Batches -lt 1) {throw 'Use an aligned saved queue slice'}
for ($i=0; $i -lt $Batches; $i++) {
    $cursor = $First + 128*$i
    if ($cursor -ge $queueCount) {break}
    Check-Synchronization
    $tag = '{0:D5}' -f ($cursor+1)
    $cohort = '{0}-{1:D5}' -f $tag,([Math]::Min($cursor+128,$queueCount))
    $report = 'temp/reports/RUN-0014-batches/'+$cohort+'.json'
    $plan = 'temp/reports/RUN-0014-identities/'+$cohort+'.json'
    $marker = Join-Path $Stage ('identities-'+$cohort+'.ready')
    switch ($Phase) {
        'source' {
            python -B -X utf8 $research source $cursor
            $packet = @()
            $bytes = 0
            foreach ($file in @(Get-Item -Path ('temp/query-results/Q-RUN14-B'+$tag+'-*.json') | Sort-Object Name)) {
                if ($packet.Count -and $bytes + $file.Length -gt 6291456) {
                    Publish-Files $packet ('Save bibliography source receipts for '+$cohort)
                    $packet = @()
                    $bytes = 0
                }
                $packet += [IO.Path]::GetRelativePath($root,$file.FullName)
                $bytes += $file.Length
            }
            Publish-Files (@($report)+$packet) ('Reconcile ordered bibliography positions for '+$cohort)
        }
        'identities' {
            $previousMarker = Join-Path $Stage ('identities-{0:D5}-{1:D5}.ready' -f ($cursor-127),$cursor)
            while (!(git -C $VerificationRepository ls-tree --name-only $ref -- $report) -or ($cursor -gt 0 -and !(Test-Path -LiteralPath $previousMarker))) {
                Check-Synchronization
                Start-Sleep -Seconds 4
            }
            python -B -X utf8 $research plan $cursor
            Publish-Files @($plan) ('Reuse bibliographic identities and bind missing identifier groups for '+$cohort)
            $n = (Get-Content -Raw -LiteralPath $plan | ConvertFrom-Json -Depth 100).groups.Count
            for ($offset=0; $offset -lt $n; $offset+=10) {
                python -B -X utf8 $research hydrate $cursor --offset $offset --groups 10
                $files = @(git ls-files --others --exclude-standard -- ('temp/query-results/Q-RUN14-ID-'+$cohort+'-*.json'))
                Publish-Files $files ('Read new source identifiers for '+$cohort+' wave '+$offset)
            }
            Set-Content -LiteralPath $marker -Value (git -C $VerificationRepository rev-parse $ref)
        }
        'register' {
            $previous = '{0:D5}-{1:D5}' -f ($cursor-127),$cursor
            $priorPath = 'temp/reports/RUN-0014-canonical/'+$previous+'.json'
            while (!(Test-Path -LiteralPath $marker) -or ($cursor -gt 0 -and !(git -C $VerificationRepository ls-tree --name-only $ref -- $priorPath))) {
                Check-Synchronization
                Start-Sleep -Seconds 4
            }
            $done = 'temp/reports/RUN-0014-canonical/'+$cohort+'.json'
            if (!(git -C $VerificationRepository ls-tree --name-only $ref -- $done)) {
                python -B -X utf8 $research integrate $cursor --verified-repository $VerificationRepository --powershell (Get-Process -Id $PID).Path
            }
        }
    }
}
