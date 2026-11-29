# 构建 Windows 发布物：轻量 exe 目录 + 便携 zip + Inno Setup 安装包。
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1 -SkipBuild
param(
  [switch]$SkipBuild,
  [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$version = (& python -c "from core.version import __version__; print(__version__)").Trim()
if (-not $version) { throw '无法读取 core/version.py' }
Write-Host "Building Hemou Zhijian $version"

if (-not $SkipBuild) {
  & python -m PyInstaller (Join-Path $root 'build-lite.spec') --noconfirm
  if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 失败' }
}

$dist = Join-Path $root 'dist\禾眸智鉴'
$exe = Join-Path $dist '禾眸智鉴后台.exe'
if (-not (Test-Path $exe)) { throw "没有产物：$exe" }

# PyInstaller 把 datas 放进 _internal；冻结态 BASE_DIR 是 exe 同级，必须提出来
foreach ($name in @('web', '禾眸智鉴.ico', 'config.example.json', 'gateway', 'hemou_link.py')) {
  $src = Join-Path $dist "_internal\$name"
  $dst = Join-Path $dist $name
  if ((Test-Path $src) -and -not (Test-Path $dst)) {
    if ((Get-Item $src).PSIsContainer) {
      Copy-Item $src $dst -Recurse
    } else {
      Copy-Item $src $dst
    }
  }
}

$cfg = Join-Path $dist 'config.json'
if (-not (Test-Path $cfg)) {
  Copy-Item (Join-Path $root 'config.example.json') $cfg
}
# 轻量包不含 torch/ultralytics，关闭视觉
& python (Join-Path $root 'scripts\patch_lite_config.py') $cfg
if ($LASTEXITCODE -ne 0) { throw '修改轻量包配置失败' }

$zip = Join-Path $root "dist\hemou-zhijian-v$version-win64-lite.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $dist '*') -DestinationPath $zip -CompressionLevel Optimal
Write-Host "Portable: $zip"

if (-not $SkipInstaller) {
  $iscc = @(
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:LocalAppData\Programs\Inno Setup 6\ISCC.exe"
  ) | Where-Object { Test-Path $_ } | Select-Object -First 1

  if ($iscc) {
    & $iscc "/DMyAppVersion=$version" (Join-Path $root 'packaging\installer.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup 编译失败' }
    Write-Host "Installer: dist\installer\hemou-zhijian-setup-$version.exe"
  } else {
    Write-Warning '未找到 Inno Setup 6，跳过安装包（便携 zip 已生成）'
  }
}

# 发布资产校验和（随 Release 上传，别人下载后可核对完整性）
$sums = Join-Path $root 'dist\SHA256SUMS.txt'
$assets = @(
  $zip,
  (Join-Path $root "dist\installer\hemou-zhijian-setup-$version.exe"),
  (Join-Path $root 'models\best.pt')
) | Where-Object { Test-Path $_ }
$lines = foreach ($f in $assets) {
  '{0}  {1}' -f (Get-FileHash $f -Algorithm SHA256).Hash.ToLower(), (Split-Path $f -Leaf)
}
Set-Content -Path $sums -Value $lines -Encoding ascii
Write-Host "Checksums: $sums"

Get-ChildItem (Join-Path $root 'dist') -Filter 'hemou-*' |
  Select-Object Name, @{n='MB'; e={[math]::Round($_.Length / 1MB, 1)}}
