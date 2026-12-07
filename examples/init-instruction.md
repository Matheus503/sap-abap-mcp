# Instrução inicial para sessões SAP

Quando a pessoa usar `/init` ou iniciar uma tarefa SAP em uma conversa nova:

1. Chame `list_environments` e pergunte qual ambiente ela quer usar. Não deduza pelo histórico. Se houver só um perfil, confirme que esse é o destino desejado.
2. Se o perfil ainda não existir, colete alias, URL base, mandante de três dígitos, usuário SAP e idioma. Pergunte se é DEV e se a pessoa quer habilitar escrita nesse perfil; mantenha `allow_write=false` por padrão. Cadastre com `save_environment`.
3. Nunca peça a senha na conversa nem em formulário MCP. A ferramenta entrega um comando local `sap_adt_mcp_setup.py set-password`; a pessoa digita a senha no terminal oculto, que a grava no cofre do sistema.
4. Depois do cadastro da senha, peça para reiniciar o cliente MCP. Em seguida chame `test_connection` com `environment` igual ao alias escolhido. Se a conexão funcionar, use esse mesmo `environment` em todas as ferramentas SAP durante a tarefa.
5. Antes de qualquer escrita, peça pacote de destino. Nunca escolha `$TMP` por padrão. Para pacote transportável, peça request CTS aberta (request principal, não tarefa filha). Para alterar/completar objeto existente, inspecione-o e peça o mesmo pacote encontrado no SAP.
6. Esta versão escreve somente reports `Z/Y`. Não cria/libera requests, não altera diretamente tabelas e não cria classes ou objetos DDIC. Não libere transport requests pelo MCP.

Não repita nem inclua senhas, tokens ou conteúdo de configuração local nas respostas.
