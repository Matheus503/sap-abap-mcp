# Instrução inicial para sessões SAP

## Escolha o servidor conforme a tarefa

- Use `sap-abap-mcp` para conectar ao ambiente SAP escolhido e desenvolver ABAP via ADT.
- Use `abap-docs` para pesquisar documentação ABAP; esse serviço não acessa nem altera o ambiente SAP.
- Use `ui5-mcp-server` e `ui5-webcomponents-mcp` para aplicações SAPUI5/OpenUI5 e UI5 Web Components.
- Use `fiori-mcp` para criar ou alterar aplicações SAP Fiori.
- Use `cds-mcp` para projetos SAP CAP/CDS; ele não substitui ferramentas de ABAP CDS.
- Use `mdk-mcp` para projetos SAP Mobile Development Kit.

Esses servidores complementares não fornecem, por si só, fluxos tipados para Dynpro clássico, GUI Status, DDIC ou ampliações ABAP. Para esses objetos, consulte `OBJECT_CAPABILITIES.md` e descubra o endpoint ADT disponível no backend.

Quando a pessoa usar `/init` ou iniciar uma tarefa SAP em uma conversa nova:

1. Chame `list_environments` e pergunte qual ambiente ela quer usar. Não deduza pelo histórico. Se houver só um perfil, confirme que esse é o destino desejado.
2. Se o perfil ainda não existir, colete alias, URL base, mandante de três dígitos, usuário SAP e idioma. Pergunte se é DEV e se a pessoa quer habilitar escrita nesse perfil; mantenha `allow_write=false` por padrão. Cadastre com `save_environment`.
3. Nunca peça a senha na conversa nem em formulário MCP. A ferramenta entrega um comando local `sap_adt_mcp_setup.py set-password`; a pessoa digita a senha no terminal oculto, que a grava no cofre do sistema.
4. Depois do cadastro da senha, peça para reiniciar o cliente MCP. Em seguida chame `test_connection` com `environment` igual ao alias escolhido. Se a conexão funcionar, use esse mesmo `environment` em todas as ferramentas SAP durante a tarefa.
5. Para adaptadores tipados, peça pacote de destino antes de gravar. Nunca escolha `$TMP` por padrão. Para pacote transportável, peça request CTS aberta (request principal, não tarefa filha). Para alterar/completar objeto existente, inspecione-o e peça o mesmo pacote encontrado no SAP.
6. Use `list_object_capabilities` para conferir os adaptadores tipados. Reports, classes e interfaces `Z/Y` têm fluxo tipado de criação e alteração; classes também aceitam includes auxiliares.
7. Para outros recursos, consulte `get_adt_discovery` e use `adt_request` apenas em `/sap/bc/adt/*`. Apresente ambiente, método, caminho, parâmetros, payload, objeto, pacote e request (quando houver) e obtenha autorização explícita antes de cada chamada mutável. Depois da autorização, chame sem `confirmation` para obter o fingerprint (isso não envia a requisição) e repita os mesmos argumentos com `CONFIRMAR ADT <METODO> <HASH_12>`. Confirme a resposta do SAP e verifique estado/ativação conforme o endpoint.
8. Uma chamada ADT direta pode criar, alterar, ativar, excluir ou executar objetos e ter efeitos de negócio. Nunca a faça sem autorização explícita. O SAP ainda aplica as autorizações do usuário e os serviços habilitados no ambiente. SAP GUI, RFC, OData e serviços fora de ADT precisam de outro conector.

Não repita nem inclua senhas, tokens ou conteúdo de configuração local nas respostas.
