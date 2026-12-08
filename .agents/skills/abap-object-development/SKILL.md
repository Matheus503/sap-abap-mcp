---
name: abap-object-development
description: Desenvolver, criar ou alterar objetos ABAP no SAP com sap-abap-mcp. Use para reports, classes, interfaces e outros objetos de repositório ABAP; não use para projetos UI5, Fiori, CAP ou MDK.
---

# Desenvolvimento de objetos ABAP

1. Confirme o ambiente SAP da conversa. Se ainda não houver sessão, liste os perfis, pergunte qual usar e chame `test_connection`; mantenha o alias escolhido em todas as chamadas.
2. Levante requisitos funcionais, critérios de aceite e release ABAP relevante. Antes de codificar, consulte `list_object_capabilities`, pesquise nomes candidatos e leia os objetos existentes.
3. Para criar ou alterar, confirme o alvo, pacote e request CTS aberta para pacote transportável. Não escolha `$TMP` implicitamente. Confirme que o perfil autoriza escrita.
4. Prefira adaptador tipado implementado para reports, classes e interfaces `Z/Y`. Não sobrescreva objeto ao criar. Para editar, inspecione a versão atual, confira o pacote e use o hash e a confirmação vinculados ao novo fonte.
5. Para famílias sem adaptador tipado, use `get_adt_discovery` e `adt_request` apenas com serviço publicado e contrato completo validado para o sistema/release. Não adivinhe rotas, payloads, transporte ou sequência de ativação. Se não puder validar o fluxo, indique que essa etapa precisa ser feita manualmente.
6. Antes de qualquer gravação, apresente o objeto e o efeito esperado e aguarde autorização explícita. Depois, confira a resposta de ativação e o estado final no SAP; não declare sucesso sem confirmação do backend.

Resuma fontes e objetos criados/alterados, pacote/request e ativação. Não libere request CTS.
