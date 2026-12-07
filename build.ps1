<#
.SYNOPSIS
  Сборка IP-Intelligence.exe (Windows 10/11 x64, один файл, Python не требуется).
.EXAMPLE
  .\build.ps1             # тесты + сборка
  .\build.ps1 -SkipTests  # только сборка
#>
param([switch]$SkipTests)
# Ошибки нативных команд проверяются через $LASTEXITCODE (stderr uv/pip не считается ошибкой)
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Создание виртуального окружения (Python 3.12)..."
    if (Get-Command uv -ErrorAction SilentlyContinue) { uv venv --python 3.12 .venv }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { py -3.12 -m venv .venv }
    else { python -m venv .venv }
    if ($LASTEXITCODE -ne 0) { throw "Не удалось создать .venv" }
}

Write-Host "Установка зависимостей..."
if (Get-Command uv -ErrorAction SilentlyContinue) { uv pip install --python $py -r requirements-dev.txt }
else { & $py -m pip install -r requirements-dev.txt }
if ($LASTEXITCODE -ne 0) { throw "Не удалось установить зависимости" }

if (-not $SkipTests) {
    Write-Host "Запуск тестов..."
    & $py -m pytest -q -p no:cacheprovider
    if ($LASTEXITCODE -ne 0) { throw "Тесты не пройдены — сборка остановлена" }
}

Write-Host "Сборка EXE..."
& $py -m PyInstaller --noconfirm --clean ip_intelligence.spec
if ($LASTEXITCODE -ne 0) { throw "Ошибка PyInstaller" }

$exe = Get-Item "dist\IP-Intelligence.exe"
$hash = (Get-FileHash $exe -Algorithm SHA256).Hash
Write-Host ("Готово: {0} ({1:N1} МБ)" -f $exe.FullName, ($exe.Length / 1MB))
Write-Host "SHA-256: $hash"
