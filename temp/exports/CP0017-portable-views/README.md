# CP-0017 离线书目与浏览视图

RUN-0015 的两个独立导出目录给出了相同的 139,009 条 BibTeX 记录和六个 HTML 浏览资源。当前 GitHub 连接的单条消息超过 16 MiB 即会被拒绝。此目录按文件保存 gzip 流的分片，每片分别进行 Base64 编码。index.json 登记相对路径、顺序、字节数、分片 SHA-256、压缩流 SHA-256、原文件 SHA-256 和 Git 对象号。

在仓库根目录运行下列 PowerShell。命令把七个原始文件还原到新目录，从中打开 ref.html 即可离线浏览。当作为主工作树的资源使用时，应先核对本轮归档报告和相应提交。

```powershell
$package = Join-Path (Get-Location) 'temp/exports/CP0017-portable-views'
$target = Join-Path (Get-Location) 'CP0017-restored'
$index = Get-Content -Raw -Encoding UTF8 (Join-Path $package 'index.json') | ConvertFrom-Json
if (Test-Path $target) { throw "Output already exists: $target" }
New-Item -ItemType Directory -Path $target | Out-Null
foreach ($file in $index.files) {
    $buffer = [IO.MemoryStream]::new()
    foreach ($part in $file.parts) {
        $source = Join-Path $package $part.path
        if ((Get-FileHash -Algorithm SHA256 -Path $source).Hash.ToLowerInvariant() -ne $part.sha256) { throw $part.path }
        $data = [Convert]::FromBase64String([IO.File]::ReadAllText($source))
        if ($buffer.Length -ne $part.compressed_offset -or $data.Length -ne $part.compressed_bytes) { throw $part.path }
        $buffer.Write($data, 0, $data.Length)
    }
    $buffer.Position = 0
    $sha = [Security.Cryptography.SHA256]::Create()
    $compressedHash = [BitConverter]::ToString($sha.ComputeHash($buffer)).Replace('-','').ToLowerInvariant()
    $sha.Dispose()
    if ($compressedHash -ne $file.gzip_sha256) { throw $file.path }
    $buffer.Position = 0
    $destination = Join-Path $target $file.path
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination)) | Out-Null
    $gzip = [IO.Compression.GzipStream]::new($buffer, [IO.Compression.CompressionMode]::Decompress)
    $writer = [IO.File]::CreateNew($destination)
    try { $gzip.CopyTo($writer) } finally { $writer.Dispose(); $gzip.Dispose(); $buffer.Dispose() }
    if ((Get-Item -LiteralPath $destination).Length -ne $file.bytes -or (Get-FileHash -Algorithm SHA256 -Path $destination).Hash.ToLowerInvariant() -ne $file.sha256) { throw $file.path }
    Write-Output "$($file.path)  $($file.sha256)"
}
```

云端 Linux 工作区也可以从仓库根目录运行下列命令。只需 Python 标准库。

```bash
python3 - <<'PY'
from pathlib import Path
import base64, gzip, hashlib, json
package = Path("temp/exports/CP0017-portable-views")
target = Path("CP0017-restored")
target.mkdir(exist_ok=False)
digest = lambda data: hashlib.sha256(data).hexdigest()
for file in json.loads((package / "index.json").read_bytes())["files"]:
    compressed = bytearray()
    for part in file["parts"]:
        encoded = (package / part["path"]).read_bytes()
        assert digest(encoded) == part["sha256"] and len(encoded) == part["bytes"]
        chunk = base64.b64decode(encoded.strip(), validate=True)
        assert len(chunk) == part["compressed_bytes"] and len(compressed) == part["compressed_offset"]
        compressed.extend(chunk)
    assert digest(compressed) == file["gzip_sha256"]
    raw = gzip.decompress(compressed)
    assert len(raw) == file["bytes"] and digest(raw) == file["sha256"]
    destination = target / file["path"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(raw)
    print(file["path"], file["sha256"])
PY
```
