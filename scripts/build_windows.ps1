# Build "AI Audio Director" on Windows with PyInstaller.
#
# Usage (PowerShell, in the project folder):
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
# Needs: Python 3.10-3.12 (python.org installer; "py -3.12" recommended) + internet for pip.
# Output: dist\AI Audio Director\AI Audio Director.exe  and  dist\AI-Audio-Director-Windows.zip
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

$pyExe = "py"
$pyArgs = @("-3.12")
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $pyExe = "python"
        $pyArgs = @()
    } else {
        Write-Host "Không tìm thấy Python. Cài Python 3.12 từ https://www.python.org/downloads/windows/"
        exit 1
    }
}

if (-not (Test-Path ".venv-build")) {
    & $pyExe @pyArgs -m venv .venv-build
}
$venvPy = ".\.venv-build\Scripts\python.exe"
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -q -r requirements.txt -r requirements-build.txt

& $venvPy -m PyInstaller --noconfirm --clean packaging\AI-Audio-Director.spec
if ($LASTEXITCODE -ne 0) {
    Write-Host "PyInstaller lỗi — xem log ở trên."
    exit $LASTEXITCODE
}

$exe = "dist\AI Audio Director\AI Audio Director.exe"
if (-not (Test-Path $exe)) {
    Write-Host "Không thấy $exe"
    exit 1
}

$zip = "dist\AI-Audio-Director-Windows.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path "dist\AI Audio Director\*" -DestinationPath $zip -Force

Write-Host ""
Write-Host "Xong: $exe"
Write-Host "File để chia sẻ / upload: $zip"
Write-Host "FFmpeg vẫn cần cài riêng (winget install Gyan.FFmpeg); nếu app không thấy, đặt đường dẫn trong Settings → Paths & Data."

$installerScript = Join-Path $PSScriptRoot "build_windows_installer.ps1"
if (Test-Path $installerScript) {
    Write-Host ""
    Write-Host "--- Bộ cài .exe (Inno Setup) ---"
    & $installerScript
    if ($LASTEXITCODE -ne 0) {
        Write-Host "(Bỏ qua bộ cài .exe — cài Inno Setup 6 rồi chạy lại: winget install JRSoftware.InnoSetup)"
    }
}
