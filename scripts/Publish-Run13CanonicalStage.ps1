[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Stage,
    [Parameter(Mandatory)][int]$Start,
    [Parameter(Mandatory)][int]$End,
    [Parameter(Mandatory)][string]$VerificationRepository,
    [ValidateSet('RUN-0013','RUN-0014')][string]$RunId = 'RUN-0013'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$label = ($Start+1).ToString('D5') + '-' + $End.ToString('D5')
$report = 'temp/reports/' + $RunId + '-canonical/' + $label + '.json'
$paths = @('temp/partitions', ':(top,glob)temp/*.jsonl', $report)
& (Join-Path $PSScriptRoot 'Publish-Run13Batch.ps1') -RunId $RunId -VerificationRepository $VerificationRepository -Paths $paths -Message ('Register canonical references and recursive frontier for '+$RunId+' parents '+($Start+1)+' through '+$End) -Prepare {
    if ($RunId -eq 'RUN-0013') {
        python -B -X utf8 (Join-Path $PSScriptRoot 'run13_p3.py') install $Start $End --stage $Stage
    } else {
        python -B -X utf8 (Join-Path $PSScriptRoot 'run14_recursive.py') install $Start --stage $Stage
    }
}
