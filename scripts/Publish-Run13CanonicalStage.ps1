[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Stage,
    [Parameter(Mandatory)][int]$Start,
    [Parameter(Mandatory)][int]$End,
    [Parameter(Mandatory)][string]$VerificationRepository
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$label = ($Start+1).ToString('D5') + '-' + $End.ToString('D5')
$report = 'temp/reports/RUN-0013-canonical/' + $label + '.json'
$paths = @('temp/partitions', ':(top,glob)temp/*.jsonl', $report)
& (Join-Path $PSScriptRoot 'Publish-Run13Batch.ps1') -VerificationRepository $VerificationRepository -Paths $paths -Message ('Register canonical references and recursive frontier for CP14 parents '+($Start+1)+' through '+$End) -Prepare {
    python -B -X utf8 (Join-Path $PSScriptRoot 'run13_p3.py') install $Start $End --stage $Stage
}
