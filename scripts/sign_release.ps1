# Sign the portable exe and installer with signtool.exe (Windows SDK).
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\sign_release.ps1 -Pfx cert.pfx
#   powershell -ExecutionPolicy Bypass -File scripts\sign_release.ps1 -Pfx cert.pfx -Password ***
#
# Without a code-signing certificate, Windows SmartScreen will show an unknown
# publisher warning. This script only wraps signtool; it does not create certs.
param(
  [Parameter(Mandatory = $true)][string]$Pfx,
  [string]$Password = '',
  [string]$TimestampUrl = 'http://timestamp.digicert.com',
  [string[]]$Files
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

if (-not (Test-Path $Pfx)) { throw "PFX not found: $Pfx" }

$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" `
  -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
  Where-Object { $_.FullName -match '\\x64\\' } |
  Select-Object -First 1
if (-not $signtool) {
  throw 'signtool.exe not found. Install the Windows SDK signing tools.'
}

if (-not $Files -or $Files.Count -eq 0) {
  $Files = @()
  $installer = Get-ChildItem (Join-Path $root 'dist\installer') `
    -Filter 'hemou-zhijian-setup-*.exe' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
  if ($installer) { $Files += $installer.FullName }
  $exe = Join-Path $root 'dist\禾眸智鉴\禾眸智鉴后台.exe'
  if (Test-Path $exe) { $Files += $exe }
}

if (-not $Files) { throw 'No files to sign. Build first: scripts\build_release.ps1' }

foreach ($file in $Files) {
  if (-not (Test-Path $file)) { Write-Warning "missing: $file"; continue }
  $signArgs = @('sign', '/fd', 'SHA256', '/tr', $TimestampUrl, '/td', 'SHA256', '/f', $Pfx)
  if ($Password) { $signArgs += @('/p', $Password) }
  $signArgs += $file
  & $signtool.FullName @signArgs
  if ($LASTEXITCODE -ne 0) { throw "sign failed: $file" }
  Write-Host "signed: $file"
}
