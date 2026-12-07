$ErrorActionPreference = "Stop"

$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $projectDir

$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    $bootstrap = "py"
    $bootstrapArgs = @("-3")
} else {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw "Python 3.11+ não foi encontrado. Instale-o e execute setup.ps1 novamente."
    }
    $bootstrap = $pythonCommand.Source
    $bootstrapArgs = @()
}

$versionText = & $bootstrap @bootstrapArgs -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0) { throw "Não foi possível iniciar Python." }
$version = [version]$versionText
if ($version -lt [version]"3.11") { throw "Encontrado Python $versionText; este pacote precisa de Python 3.11 ou superior." }

$venvDir = Join-Path $projectDir ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $bootstrap @bootstrapArgs -m venv $venvDir
    if ($LASTEXITCODE -ne 0) { throw "Falha ao criar o ambiente virtual." }
}
& $venvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Falha ao atualizar pip." }
& $venvPython -m pip install -r (Join-Path $projectDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar dependências." }

Write-Host ""
Write-Host "Escolha o cliente MCP para registrar:"
Write-Host "1 - Codex"
Write-Host "2 - Claude Code"
Write-Host "3 - Claude Desktop"
Write-Host "4 - Cursor"
$selection = Read-Host "Número (1-4)"
$clients = @{ "1" = "codex"; "2" = "claude-code"; "3" = "claude-desktop"; "4" = "cursor" }
if (-not $clients.ContainsKey($selection)) { throw "Seleção inválida." }
& $venvPython (Join-Path $projectDir "sap_adt_mcp_setup.py") register-host --client $clients[$selection]
if ($LASTEXITCODE -ne 0) { throw "Falha ao registrar o MCP no cliente escolhido." }

if ((Read-Host "Cadastrar um ambiente SAP agora? (s/N)").Trim().ToLower() -in @("s", "sim", "y", "yes")) {
    & $venvPython (Join-Path $projectDir "sap_adt_mcp_setup.py") configure
    if ($LASTEXITCODE -ne 0) { throw "Falha ao cadastrar o ambiente SAP." }
}

Write-Host ""
Write-Host "Setup concluído. Reinicie o cliente MCP, abra uma conversa nova e use /init."
