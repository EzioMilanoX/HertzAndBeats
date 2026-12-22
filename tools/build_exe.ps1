<#
.SYNOPSIS
    Constroi o executavel standalone de Hertz & Beats do zero, numa venv
    de build LIMPA e descartavel -- um unico comando.

.DESCRIPTION
    Orquestra o fluxo completo:
        1. Recria .build_venv do zero (nunca reaproveita uma venv velha,
           pra nunca misturar um build anterior com dependencias novas)
        2. pip install -r requirements-frozen.txt (numpy, pygame-ce, pyinstaller)
        3. pip install --no-deps a engine pela tag de requirements-engine.txt
           (instalacao normal, do GitHub; ver comentario em
           requirements-frozen.txt sobre por que --no-deps e' necessario)
        4. pyinstaller hertz_build.spec --clean
        5. roda o executavel novo com --conferir-pacote: confere cada arquivo
           do bundle_manifest.json dentro do pacote (ouroboros.bootstrap.
           bundle_check) e falha o script se faltar algum (codigo 1)

    Resultado: dist\HertzAndBeats\HertzAndBeats.exe, pronto pra copiar pro
    PC de qualquer jogador -- nenhum Python necessario la.

.EXAMPLE
    .\tools\build_exe.ps1
#>
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$VenvDir = Join-Path $ProjectRoot ".build_venv"
Write-Host "==> 1/5: recriando a venv de build limpa em '$VenvDir'..." -ForegroundColor Cyan
if (Test-Path $VenvDir) {
    Remove-Item -Recurse -Force $VenvDir
}
python -m venv $VenvDir

$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "`n==> 2/5: instalando dependencias base (numpy, pygame-ce, pyinstaller)..." -ForegroundColor Cyan
& $VenvPython -m pip install --upgrade pip --quiet
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements-frozen.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install das dependencias base falhou (exit $LASTEXITCODE)" }

Write-Host "`n==> 3/5: instalando a engine pela tag (--no-deps -- ver requirements-frozen.txt)..." -ForegroundColor Cyan
& $VenvPython -m pip install --no-deps -r (Join-Path $ProjectRoot "requirements-engine.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install da engine falhou (exit $LASTEXITCODE)" }

Write-Host "`n==> 4/5: rodando o PyInstaller..." -ForegroundColor Cyan
& $VenvPython -m PyInstaller (Join-Path $ProjectRoot "hertz_build.spec") --clean --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou (exit $LASTEXITCODE) -- confira a saida acima." }

$ExePath = Join-Path $ProjectRoot "dist\HertzAndBeats\HertzAndBeats.exe"
if (-not (Test-Path $ExePath)) {
    throw "PyInstaller terminou mas '$ExePath' nao existe -- confira a saida acima."
}

# O .exe nao tem console (console=False no .spec): o resultado vem so' pelo
# codigo de saida, por isso Start-Process -Wait -PassThru.
Write-Host "`n==> 5/5: conferindo o pacote (--conferir-pacote)..." -ForegroundColor Cyan
$Check = Start-Process -FilePath $ExePath -ArgumentList "--conferir-pacote" -Wait -PassThru -NoNewWindow
if ($Check.ExitCode -ne 0) {
    throw "Pacote INCOMPLETO (exit $($Check.ExitCode)): algum arquivo listado em build\hertz_build\bundle_manifest.json nao chegou a dist\HertzAndBeats\_internal\ -- compare os dois."
}

Write-Host "`nBuild concluido e conferido: $ExePath" -ForegroundColor Green
Write-Host "Copie a pasta INTEIRA 'dist\HertzAndBeats\' pro PC do jogador."
