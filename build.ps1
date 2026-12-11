# Script de compilação limpa do SopranosVPN + Instalador (sem numpy)
# Execute no PowerShell dentro da pasta tortuvpn_reconstruido:
#   .\build.ps1

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv_build")) {
    Write-Host "[1/4] Criando ambiente virtual limpo (.venv_build)..."
    python -m venv .venv_build
}

$py = ".\.venv_build\Scripts\python.exe"
$pyi = ".\.venv_build\Scripts\pyinstaller.exe"

Write-Host "[2/4] Instalando dependencias minimas (customtkinter, pillow, pystray, pyinstaller)..."
& $py -m pip install --upgrade pip
& $py -m pip install customtkinter pillow pystray pyinstaller

Write-Host "[3/4] Compilando SopranosVPN.exe (--onefile --windowed --uac-admin)..."
& $pyi `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --uac-admin `
    --name "SopranosVPN" `
    --icon "sopranos_icon.ico" `
    --add-data "sopranos_bg.png;." `
    --add-data "sopranos_logo.png;." `
    --add-data "sopranos_icon.ico;." `
    --exclude-module numpy `
    --exclude-module scipy `
    --exclude-module matplotlib `
    tortuvpn.py

Write-Host "[4/4] Compilando SopranosVPN-Setup.exe (instalador Windows)..."
& $pyi `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --uac-admin `
    --name "SopranosVPN-Setup" `
    --icon "sopranos_icon.ico" `
    --add-data "dist\SopranosVPN.exe;." `
    --add-data "sopranos_icon.ico;." `
    --exclude-module numpy `
    --exclude-module scipy `
    --exclude-module matplotlib `
    installer.py

Write-Host ""
Write-Host "Build concluido!"
Get-FileHash -Algorithm SHA256 "$PSScriptRoot\dist\SopranosVPN.exe", "$PSScriptRoot\dist\SopranosVPN-Setup.exe" | Format-Table Path, Hash -AutoSize
