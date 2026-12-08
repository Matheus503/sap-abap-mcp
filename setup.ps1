$ErrorActionPreference = "Stop"

$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $projectDir

$nodeCommand = Get-Command node -ErrorAction SilentlyContinue
$npxCommand = Get-Command npx -ErrorAction SilentlyContinue
if (-not $nodeCommand -or -not $npxCommand) {
    throw "Node.js/npx não foi encontrado. Execute: winget install --id OpenJS.NodeJS.LTS -e --source winget. Depois feche e reabra o PowerShell e rode: powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1. Alternativa: https://nodejs.org/en/download/."
}
$nodeVersionText = (& $nodeCommand.Source --version).Trim().TrimStart("v")
if ($LASTEXITCODE -ne 0) { throw "Não foi possível iniciar Node.js." }
try { $nodeVersion = [version]$nodeVersionText } catch { throw "Versão inesperada do Node.js: $nodeVersionText" }
if ($nodeVersion -lt [version]"24.11.1") {
    throw "Encontrado Node.js $nodeVersionText; este conjunto precisa de Node.js 24.11.1 ou superior. Atualize para Node.js LTS: winget install --id OpenJS.NodeJS.LTS -e --source winget. Depois reabra o PowerShell e execute setup.ps1 novamente. Alternativa: https://nodejs.org/en/download/."
}

$pyLauncher = Get-Command py -ErrorAction SilentlyContinue
if ($pyLauncher) {
    $bootstrap = "py"
    $bootstrapArgs = @("-3")
} else {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw "Python 3.11+ não foi encontrado. Execute: winget install --id Python.Python.3.13 -e --source winget. Depois feche e reabra o PowerShell e rode: powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1. Alternativa: https://www.python.org/downloads/windows/."
    }
    $bootstrap = $pythonCommand.Source
    $bootstrapArgs = @()
}

$versionText = & $bootstrap @bootstrapArgs -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0) { throw "Não foi possível iniciar Python." }
$version = [version]$versionText
if ($version -lt [version]"3.11") { throw "Encontrado Python $versionText; este pacote precisa de Python 3.11 ou superior. Instale: winget install --id Python.Python.3.13 -e --source winget. Depois reabra o PowerShell e execute setup.ps1 novamente. Alternativa: https://www.python.org/downloads/windows/." }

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

$clients = @{ "1" = "codex"; "2" = "claude-code"; "3" = "claude-desktop"; "4" = "cursor" }
do {
    Write-Host ""
    Write-Host "Escolha o cliente para registrar o conjunto de servidores MCP:"
    Write-Host "1 - Codex"
    Write-Host "2 - Claude Code (CLI)"
    Write-Host "3 - Claude Desktop"
    Write-Host "4 - Cursor"
    $selection = (Read-Host "Digite o número desejado (1-4)").Trim()
    if (-not $clients.ContainsKey($selection)) {
        Write-Host "Opção inválida. Digite 1, 2, 3 ou 4." -ForegroundColor Yellow
    }
} until ($clients.ContainsKey($selection))

& $venvPython (Join-Path $projectDir "sap_adt_mcp_setup.py") register-host --client $clients[$selection]
if ($LASTEXITCODE -ne 0) {
    Write-Host "Cadastro não concluído. Corrija o erro acima e execute setup.ps1 novamente." -ForegroundColor Red
    exit $LASTEXITCODE
}

if ((Read-Host "Cadastrar um ambiente SAP agora? (s/N)").Trim().ToLower() -in @("s", "sim", "y", "yes")) {
    & $venvPython (Join-Path $projectDir "sap_adt_mcp_setup.py") configure
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Cadastro do ambiente não concluído. Corrija o erro acima e execute configure novamente." -ForegroundColor Red
        exit $LASTEXITCODE
    }
}

Write-Host ""
Write-Host "Setup concluído. Reinicie o cliente MCP, abra uma conversa nova e envie: Inicie uma sessão SAP usando sap-abap-mcp."
