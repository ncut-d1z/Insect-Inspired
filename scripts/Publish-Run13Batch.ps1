[CmdletBinding()]
param(
    [Parameter(Mandatory)][string[]]$Paths,
    [Parameter(Mandatory)][string]$Message,
    [Parameter(Mandatory)][string]$VerificationRepository,
    [scriptblock]$Prepare,
    [ValidatePattern('^RUN-[0-9]{4}$')][string]$RunId = 'RUN-0013'
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$root = git rev-parse --show-toplevel
Set-Location -LiteralPath $root
$private = git rev-parse --absolute-git-dir
$halt = Join-Path $private ($RunId+'-sync-halt')
$ref = 'refs/verification/run'+[int]$RunId.Substring(4)
$mutex = [Threading.Mutex]::new($false,'Local\InsectInspiredMainRun0013')
$locked = $false
$committed = $false
try {
    while (!$locked) {
        if (Test-Path -LiteralPath $halt) {throw 'Earlier native Git synchronization requires recovery'}
        $locked = $mutex.WaitOne(10000)
    }
    if ((git branch --show-current) -cne 'main' -or (Test-Path -LiteralPath $halt) -or @(git diff --cached --name-only).Count) {throw 'Inspect branch, sync marker or staged changes'}
    if ((git -C $VerificationRepository rev-parse --is-bare-repository) -cne 'true' -or (Test-Path -LiteralPath (Join-Path $VerificationRepository 'objects/info/alternates'))) {throw 'Independent native object store required'}
    if ((git rev-parse HEAD) -cne (git -C $VerificationRepository rev-parse $ref)) {throw 'Current main needs readback'}
    if ($Prepare) {& $Prepare}
    git add -A -- @Paths
    if (!@(git diff --cached --name-only).Count) {return}
    git diff --cached --check
    # Keep full-store repacking out of the shared research publication lock.
    git -c maintenance.auto=false -c gc.auto=0 commit --quiet -m $Message
    $committed = $true
    $head = git rev-parse HEAD
    $tree = git rev-parse 'HEAD^{tree}'
    git -c maintenance.auto=false -c gc.auto=0 push --quiet origin refs/heads/main:refs/heads/main
    try {
        git -C $VerificationRepository -c http.lowSpeedTime=45 -c http.lowSpeedLimit=512 -c credential.interactive=false fetch --quiet --no-auto-maintenance --no-tags 'https://github.com/ncut-d1z/Insect-Inspired.git' ('refs/heads/main:'+$ref)
    } catch {
        git -C $VerificationRepository fetch --quiet --no-auto-maintenance --no-tags (git remote get-url origin) ('refs/heads/main:'+$ref)
    }
    if ($head -cne (git -C $VerificationRepository rev-parse $ref) -or $tree -cne (git -C $VerificationRepository rev-parse ($ref+'^{tree}'))) {throw 'Independent GitHub readback differs'}
    git log -1 --format='%h %s'
} catch {
    if ($committed -and !(Test-Path -LiteralPath $halt)) {[IO.File]::WriteAllText($halt,$_.Exception.Message)}
    throw
} finally {
    if ($locked) {$mutex.ReleaseMutex()}
    $mutex.Dispose()
}
