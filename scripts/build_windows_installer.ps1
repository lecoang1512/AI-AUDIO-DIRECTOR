# Build the Windows installer (.exe) for "AI Audio Director" with Inno Setup.
#
# Usage (PowerShell, in the project folder, AFTER scripts\build_windows.ps1):
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows_installer.ps1
# Needs: dist\AI Audio Director\AI Audio Director.exe (from build_windows.ps1)
#        + Inno Setup 6:  winget install JRSoftware.InnoSetup
#                         (or: choco install innosetup)
# Output: dist\AI-Audio-Director-Setup-<version>.exe
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$exe = "dist\AI Audio Director\AI Audio Director.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Chưa có $exe — chạy scripts\build_windows.ps1 trước."
    exit 1
}

$version = "0.0.0"
if (Test-Path "app\version.py") {
    $match = Select-String -Path "app\version.py" -Pattern '__version__\s*=\s*"([^"]+)"' | Select-Object -First 1
    if ($match) { $version = $match.Matches[0].Groups[1].Value }
}

$iscc = $null
$candidates = @()
if (${env:ProgramFiles(x86)}) { $candidates += (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe") }
if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe") }
if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe") }
foreach ($candidate in $candidates) {
    if ($candidate -and (Test-Path $candidate)) { $iscc = $candidate; break }
}
if (-not $iscc) {
    $cmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) {
    Write-Host "Không tìm thấy Inno Setup 6 (ISCC.exe)."
    Write-Host "Cài bằng: winget install JRSoftware.InnoSetup   (hoặc: choco install innosetup)"
    exit 1
}

Write-Host "Dùng Inno Setup: $iscc"
Write-Host "Phiên bản app: $version"
& $iscc "/DMyAppVersion=$version" "packaging\windows_installer.iss"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Inno Setup lỗi — xem log ở trên."
    exit $LASTEXITCODE
}

$setup = "dist\AI-Audio-Director-Setup-$version.exe"
if (-not (Test-Path $setup)) {
    Write-Host "Không thấy $setup"
    exit 1
}

Write-Host ""
Write-Host "Xong bộ cài: $setup"
Write-Host "Trên Windows: nhấp đôi file này để cài (không cần quyền Admin), hoặc PowerShell: .\$setup"
Write-Host "FFmpeg vẫn cần cài riêng (winget install Gyan.FFmpeg); nếu app không thấy, đặt đường dẫn trong Settings → Paths & Data."
