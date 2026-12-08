# SAP ABAP MCP

Conector local para desenvolvimento ABAP via ADT, compartilhável entre Codex, Claude e Cursor. O código é comum; cada pessoa configura seus ambientes e credenciais na própria máquina.

## Escopo atual

- A matriz detalhada esta em [OBJECT_CAPABILITIES.md](OBJECT_CAPABILITIES.md) e pode ser consultada no MCP pela ferramenta **list_object_capabilities**.
- Acessa sistemas ABAP com o endpoint HTTP ADT habilitado e alcançável pela rede/VPN. A autenticação atual usa usuário e senha SAP via HTTP Basic, armazenados no cofre local.
- Pesquisa objetos, lê fontes e lista pacotes.
- Pode criar, completar e alterar reports `Z/Y`, classes e interfaces `Z/Y`. Para classes, também pode alterar os includes `definitions`, `implementations`, `macros` e `testclasses`. As gravações exigem `allow_write=true`; veja a configuração padrão em [Escrita em DEV](#escrita-em-dev).
- Escrita em pacote transportável exige pacote e request CTS existente nos adaptadores tipados. `$TMP` só é usado quando escolhido explicitamente.
- `adt_request` permite chamar endpoints ADT publicados pelo SAP selecionado para outros tipos, como funções, DDIC, CDS/RAP e ampliações. Esses fluxos usam o contrato específico do backend e ainda não têm adaptadores tipados.
- O acesso geral fica em `/sap/bc/adt/*`. SAP GUI, RFC, OData e serviços fora de ADT precisam de outro conector.

Os adaptadores tipados cobrem os fluxos mais comuns; `adt_request` dá acesso aos demais serviços ADT publicados pelo sistema. A matriz distingue os fluxos automatizados do acesso de baixo nível.

O alcance depende dos serviços ADT e da autenticação habilitados no ambiente. OAuth2, SSO/SAML, Kerberos/SPNEGO e certificado de cliente como identidade ainda precisam de adaptadores de autenticação. Sistemas sem ADT HTTP, SAP Business One e integrações RFC/OData exigem conectores diferentes.

## MCPs complementares registrados pelo setup

Além do `sap-abap-mcp`, o setup registra seis servidores de apoio:

| Servidor | Uso principal |
| --- | --- |
| `abap-docs` | Pesquisa documentação ABAP no [servidor HTTP](https://mcp-abap.marianzeis.de/mcp). |
| `ui5-mcp-server` ([`@ui5/mcp-server@0.3.3`](https://www.npmjs.com/package/@ui5/mcp-server)) | Criação e validação de projetos SAPUI5/OpenUI5, diretrizes e referências de API. |
| `fiori-mcp` ([`@sap-ux/fiori-mcp-server@1.18.1`](https://www.npmjs.com/package/@sap-ux/fiori-mcp-server)) | Criação e modificação de aplicações SAP Fiori e tarefas relacionadas a metadados OData. |
| `cds-mcp` ([`@cap-js/mcp-server@0.1.0`](https://www.npmjs.com/package/@cap-js/mcp-server)) | Documentação e pesquisa de modelos em projetos SAP CAP/CDS; não é um adaptador de ABAP CDS. |
| `ui5-webcomponents-mcp` ([`@ui5/webcomponents-mcp-server@0.1.2`](https://www.npmjs.com/package/@ui5/webcomponents-mcp-server)) | Consulta de documentação e APIs de SAP UI5 Web Components. |
| `mdk-mcp` ([`@sap/mdk-mcp-server@0.4.4`](https://www.npmjs.com/package/@sap/mdk-mcp-server)) | Documentação e ferramentas para projetos SAP Mobile Development Kit (MDK). |

Esses servidores ampliam o apoio a documentação e desenvolvimento de aplicações. Eles não substituem o conector ADT e não adicionam, por si só, fluxos tipados de criação para telas clássicas Dynpro, GUI Status, DDIC ou ampliações ABAP.

## Instalação rápida

Cada instalação precisa de Python 3.11 ou superior, Node.js 24.11.1 ou superior, acesso ao npm/npx e um cliente MCP que suporte `stdio` e HTTP remoto. Para conectar ao SAP, também é necessária rede/VPN e um usuário SAP próprio. O Node.js é necessário para os servidores complementares, em especial o MDK MCP.

Para uma instalação nova no Windows, siga o [guia passo a passo](Guia%20SAP%20ABAP%20MCP.html). Ele verifica Git, Python e Node.js e indica como instalar somente o que estiver faltando.

### Windows PowerShell

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1
```

### macOS/Linux

```bash
bash setup.sh
```

O instalador cria `.venv`, instala as dependências Python, registra os sete servidores MCP e disponibiliza as skills ABAP para o cliente escolhido, preservando outras configurações MCP existentes. As skills ficam versionadas em `.agents/skills` para Codex e Cursor; para Claude Code, o setup as copia para `~/.claude/skills`; para Claude Desktop, gera ZIPs em `dist/claude-skills` para importação em **Customize > Skills**. Após atualizar o repositório, execute o setup novamente para atualizar as skills instaladas; no Claude Desktop, importe os ZIPs atualizados. Os pacotes npm ficam fixados em versões e são baixados pelo `npx` na primeira inicialização; é necessária conexão com a internet nesse primeiro uso. O setup pode cadastrar o primeiro ambiente SAP ou deixar isso para a primeira conversa.

Reinicie o cliente depois do setup. Abra este repositório no cliente de desenvolvimento e, em uma conversa nova, envie a mensagem `Inicie uma sessão SAP usando sap-abap-mcp.`. No Claude Desktop, importe os ZIPs gerados e habilite as skills. É uma instrução em texto normal, independente de comandos especiais. Codex, Claude Code e Cursor também recebem as instruções do projeto pelos arquivos `AGENTS.md`, `CLAUDE.md` e `.cursor/rules/`.

Skills incluídas: `abap-object-development` para desenvolvimento ABAP; `sap-gap-delivery` para implementar demandas GAP; `abap-unit-tests` para testes ABAP Unit; e `abap-atc-check` para verificar ATC quando o ambiente publicar um fluxo ADT compatível, ou orientar a execução manual.

## Configuração e seleção do ambiente

Ao iniciar uma sessão, o MCP lista os ambientes cadastrados. A pessoa escolhe um alias, como `DEV_EXEMPLO`, e o assistente testa a conexão antes de qualquer trabalho. Todas as chamadas seguintes devem incluir esse alias em `environment`, para não misturar destinos.

Se o ambiente ainda não estiver cadastrado, o assistente coleta alias, URL base, mandante, usuário e idioma, e chama `save_environment`. Essa ferramenta grava somente metadados locais, sem senha. Em seguida, o assistente fornece o comando para armazenar a senha localmente.

No terminal local, a pessoa executa o comando com o alias indicado. A senha pode ser digitada ou colada e ficará visível no terminal durante a entrada; a credencial fica no gerenciador de credenciais do sistema operacional:

```powershell
.\.venv\Scripts\python.exe .\sap_adt_mcp_setup.py set-password --environment DEV_EXEMPLO
```

```bash
.venv/bin/python sap_adt_mcp_setup.py set-password --environment DEV_EXEMPLO
```

Depois, reinicie o cliente MCP e envie novamente `Inicie uma sessão SAP usando sap-abap-mcp.` para chamar `test_connection`. Também é possível cadastrar um perfil completo pelo terminal:

```powershell
.\.venv\Scripts\python.exe .\sap_adt_mcp_setup.py configure
```

```bash
.venv/bin/python sap_adt_mcp_setup.py configure
```

No Windows, o comando tenta ler os destinos do SAP Logon em `SAPUILandscape.xml` e lista as conexões encontradas. Para conexões diretas com porta SAP GUI `32NN`, sugere `https://host:443NN`; se o ICM usar uma porta customizada ou a conexão usar message server/Web Dispatcher, informe a URL ADT correta no prompt.

Os perfis ficam no diretório de configuração pessoal do sistema operacional. O arquivo contém URL, mandante, usuário e política de escrita, nunca senhas. A senha é separada por alias e usuário no cofre local.

## Escrita em DEV

O cadastro pelo comando local `configure` habilita escrita ADT, desativa validação TLS e não configura um arquivo CA. Perfis criados pelo fluxo `save_environment` mantêm `allow_write=false` por padrão. A escrita libera os adaptadores tipados para reports, classes e interfaces `Z/Y` e as chamadas mutáveis da ferramenta `adt_request`; as autorizações do usuário SAP e os serviços publicados pelo backend continuam determinando o que pode ser feito.

Antes de criar, a pessoa informa explicitamente o pacote e, se for transportável, a request CTS aberta. Para editar ou completar um objeto existente pelos adaptadores tipados, o MCP inspeciona o fonte e exige o pacote atual, a request quando aplicável e confirmação vinculada ao fonte proposto.

Para usar `adt_request`, consulte `get_adt_discovery` e confirme o ambiente e o endpoint. Mostre ao usuário método, caminho, parâmetros, tipo de conteúdo e efeito esperado e obtenha autorização explícita. Depois, chame sem `confirmation` para receber o fingerprint — essa tentativa não envia a requisição — e repita os mesmos argumentos com `confirmation="CONFIRMAR ADT <METODO> <HASH_12>"`. O fingerprint vincula destino, método, caminho, parâmetros, media types e hash do corpo. Siga o fluxo ADT de lock, ativação, request e verificação; uma chamada direta pode criar, alterar, ativar, excluir ou executar objetos. Se o endpoint, contrato ou fluxo não puder ser validado, informe que a operação precisa ser feita manualmente. A ferramenta não cria nem libera requests por um fluxo tipado, mas o endpoint CTS ADT pode ser chamado se estiver disponível e autorizado.

## Configuração dos clientes

O instalador registra o processo local e os servidores complementares, usando a mesma pasta clonada para `sap-abap-mcp`. Se preferir configurar manualmente, adapte os exemplos em [examples](examples/). Os exemplos de comando e caminho usam Windows; em macOS/Linux, troque `cmd /c npx ...` por `npx` com os mesmos argumentos. Os clientes têm formatos diferentes; por exemplo, Codex usa sua configuração MCP própria e Cursor usa `mcp.json`.

O início da sessão usa uma mensagem em texto normal, sem depender de comandos especiais do cliente. Os arquivos de instrução incluídos neste repositório mantêm o mesmo fluxo de seleção nos clientes que leem instruções de projeto.

## Atualização

Puxe uma versão marcada do repositório e execute novamente o instalador para atualizar dependências. Depois reinicie o cliente MCP. As configurações e credenciais locais permanecem separadas do repositório.

## Não compartilhar

- Pastas `.venv`, arquivos `.env`, configurações pessoais dos clientes e logs.
- Exportações do cofre de credenciais ou senhas.
- URLs internas, mandantes e usuários reais em commits ou exemplos. Os exemplos usam placeholders.
