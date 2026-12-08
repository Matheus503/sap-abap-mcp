# Instrução inicial para sessões SAP

## Escolha o servidor conforme a tarefa

- Use `sap-abap-mcp` para conectar ao ambiente SAP escolhido e desenvolver ABAP via ADT.
- Use `abap-docs` para pesquisar documentação ABAP; esse serviço não acessa nem altera o ambiente SAP.
- Use `ui5-mcp-server` e `ui5-webcomponents-mcp` para aplicações SAPUI5/OpenUI5 e UI5 Web Components.
- Use `fiori-mcp` para criar ou alterar aplicações SAP Fiori.
- Use `cds-mcp` para projetos SAP CAP/CDS; ele não substitui ferramentas de ABAP CDS.
- Use `mdk-mcp` para projetos SAP Mobile Development Kit.

Se o fluxo não estiver coberto pelas ferramentas disponíveis ou não puder ser validado com segurança, informe simplesmente que a operação precisa ser feita manualmente.

Quando a pessoa enviar `Inicie uma sessão SAP usando sap-abap-mcp.` ou iniciar uma tarefa SAP em uma conversa nova:

1. Chame `list_environments` e pergunte qual ambiente ela quer usar. Não deduza pelo histórico. Se houver só um perfil, confirme que esse é o destino desejado.
2. Se o perfil ainda não existir, colete alias, URL base, mandante de três dígitos, usuário SAP e idioma. Pergunte se é DEV e se a pessoa quer habilitar escrita nesse perfil; mantenha `allow_write=false` por padrão. Cadastre com `save_environment`.
3. Nunca peça a senha na conversa nem em formulário MCP. A ferramenta entrega um comando local `sap_adt_mcp_setup.py set-password`; a pessoa digita a senha no terminal oculto, que a grava no cofre do sistema.
4. Depois do cadastro da senha, peça para reiniciar o cliente MCP. Em seguida chame `test_connection` com `environment` igual ao alias escolhido. Se a conexão funcionar, use esse mesmo `environment` em todas as ferramentas SAP durante a tarefa.
5. Para adaptadores tipados, peça pacote de destino antes de gravar. Nunca escolha `$TMP` por padrão. Para pacote transportável, peça request CTS aberta (request principal, não tarefa filha). Para alterar/completar objeto existente, inspecione-o e peça o mesmo pacote encontrado no SAP.
6. Use `list_object_capabilities` para conferir os adaptadores tipados. Reports, classes e interfaces `Z/Y` têm fluxo tipado de criação e alteração; classes também aceitam includes auxiliares. Se pedirem um report de teste sem nome ou fonte, proponha um nome Z/Y disponível, gere o fonte correspondente, confirme que o nome não existe com `search_objects`, apresente ambiente, nome, descrição, fonte, pacote e request, e peça autorização explícita antes de chamar `create_abap_program`.
7. Para operações sem adaptador tipado, só use `get_adt_discovery` e `adt_request` se o endpoint e o fluxo forem conhecidos e validados. Não adivinhe endpoint nem payload. Se não for possível confirmar o contrato ou o fluxo, diga brevemente que a operação precisa ser feita manualmente.
8. Antes de qualquer chamada mutável, obtenha autorização explícita. Se uma ação estiver fora das ferramentas e fluxos disponíveis, informe que ela precisa ser feita manualmente.

Não repita nem inclua senhas, tokens ou conteúdo de configuração local nas respostas.
