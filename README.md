# SAP ABAP MCP

Conector local para desenvolvimento ABAP via ADT, compartilhável entre Codex, Claude e Cursor. O código é comum; cada pessoa configura seus ambientes e credenciais na própria máquina.

## Escopo atual

- Acessa sistemas ABAP com o endpoint HTTP ADT habilitado e alcançável pela rede/VPN do desenvolvedor.
- Pesquisa objetos, lê fontes e lista pacotes.
- Pode criar, completar e alterar reports `Z/Y`. Escrita é desabilitada por perfil por padrão; habilite somente em DEV autorizado.
- Escrita em pacote transportável exige pacote e request CTS existente. `$TMP` só é usado quando escolhido explicitamente. O MCP não cria nem libera requests.
- Não cria classes, objetos DDIC, alterações diretas em tabelas ou outros tipos de objeto.

“Qualquer SAP” significa qualquer sistema ABAP compatível com ADT ao qual a pessoa tenha conectividade e autorização. Sistemas sem ADT HTTP, SAP Business One e integrações RFC/OData exigem adaptadores diferentes.

## Instalação rápida

Cada colega pode clonar este repositório público e precisa ter Python 3.11 ou superior, acesso de rede ao SAP e um usuário SAP próprio.

### Windows PowerShell

```powershell
.\setup.ps1
```

### macOS/Linux

```bash
bash setup.sh
```

O instalador cria `.venv`, instala as dependências e registra um único servidor MCP no Codex, Claude Code, Claude Desktop ou Cursor. Ele pode cadastrar o primeiro ambiente durante a instalação ou deixar isso para a primeira conversa.

Reinicie o cliente depois do setup. Abra este repositório no cliente de desenvolvimento e inicie uma sessão SAP. Codex, Claude Code e Cursor recebem as instruções do projeto pelos arquivos `AGENTS.md`, `CLAUDE.md` e `.cursor/rules/`. `/init` não é um comando MCP universal; em Claude Desktop, use o texto de [examples/init-instruction.md](examples/init-instruction.md) nas instruções do projeto ou comece a conversa pedindo para iniciar uma sessão SAP.

## Configuração e seleção do ambiente

No `/init`, o MCP lista os ambientes cadastrados. A pessoa escolhe um alias, como `DEV_EXEMPLO`, e o assistente testa a conexão antes de qualquer trabalho. Todas as chamadas seguintes devem incluir esse alias em `environment`, para não misturar destinos.

Se o ambiente ainda não estiver cadastrado, o `/init` coleta alias, URL base, mandante, usuário e idioma, e chama `save_environment`. Essa ferramenta grava somente metadados locais, sem senha. Em seguida, o assistente fornece o comando para armazenar a senha localmente.

No terminal local, a pessoa executa o comando com o alias indicado. O prompt de senha não mostra os caracteres digitados; a credencial fica no gerenciador de credenciais do sistema operacional:

```powershell
.\.venv\Scripts\python.exe .\sap_adt_mcp_setup.py set-password --environment DEV_EXEMPLO
```

```bash
.venv/bin/python sap_adt_mcp_setup.py set-password --environment DEV_EXEMPLO
```

Depois, reinicie o cliente MCP e retome o `/init` para chamar `test_connection`. Também é possível cadastrar um perfil completo pelo terminal:

```powershell
.\.venv\Scripts\python.exe .\sap_adt_mcp_setup.py configure
```

```bash
.venv/bin/python sap_adt_mcp_setup.py configure
```

Os perfis ficam no diretório de configuração pessoal do sistema operacional. O arquivo contém URL, mandante, usuário e política de escrita, nunca senhas. A senha é separada por alias e usuário no cofre local.

## Escrita em DEV

Na configuração local do perfil, `allow_write` começa como `false`. Habilite escrita somente para um perfil DEV autorizado. Isso libera as ferramentas atuais para reports `Z/Y`; não amplia o escopo de tipos de objeto suportados nem as autorizações da conta SAP.

Antes de criar, a pessoa informa explicitamente o pacote e, se for transportável, a request CTS aberta. Para editar ou completar um report existente, o MCP inspeciona o objeto e exige o pacote atual, a request quando aplicável e confirmação vinculada ao fonte proposto. Não libere a request pelo MCP.

## Configuração dos clientes

O instalador registra o processo local e usa a mesma pasta clonada. Se preferir configurar manualmente, adapte os exemplos em [examples](examples/). Os clientes têm formatos diferentes; por exemplo, Codex usa sua configuração MCP própria e Cursor usa `mcp.json`.

`/init` não é parte do protocolo MCP e cada cliente decide se oferece esse comando. Os arquivos de instrução incluídos neste repositório mantêm o mesmo fluxo de seleção nos clientes que leem instruções de projeto.

## Atualização

Puxe uma versão marcada do repositório e execute novamente o instalador para atualizar dependências. Depois reinicie o cliente MCP. As configurações e credenciais locais permanecem separadas do repositório.

## Não compartilhar

- Pastas `.venv`, arquivos `.env`, configurações pessoais dos clientes e logs.
- Exportações do cofre de credenciais ou senhas.
- URLs internas, mandantes e usuários reais em commits ou exemplos. Os exemplos usam placeholders.
