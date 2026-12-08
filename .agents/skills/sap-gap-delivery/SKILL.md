---
name: sap-gap-delivery
description: Analisar e implementar requisitos ou GAPs ABAP no SAP usando o sap-abap-mcp. Use quando a pessoa pedir análise, criação ou alteração de objetos ABAP para uma demanda funcional.
---

# Entrega de GAP ABAP

Converta a demanda em uma alteração ABAP verificável no ambiente SAP selecionado. Não presuma detalhes funcionais ausentes nem faça gravações antes da autorização explícita.

1. Se a sessão SAP ainda não estiver estabelecida nesta conversa, use `list_environments`, confirme o alias com a pessoa e valide com `test_connection`. Use o mesmo alias em todas as ferramentas seguintes.
2. Entenda o resultado esperado e os critérios de aceite. Faça primeiro a análise somente de leitura: consulte `list_object_capabilities`, pesquise objetos com `search_objects` e leia fontes relevantes com `get_source` ou `get_source_by_uri`.
3. Antes de propor escrita, confirme ambiente, pacote e request CTS aberta quando o pacote for transportável. Não escolha `$TMP` por conta própria. Verifique se o perfil permite escrita.
4. Apresente um plano curto com os objetos que pretende criar ou alterar e o efeito esperado. Aguarde autorização explícita antes de qualquer chamada mutável.
5. Prefira adaptadores tipados marcados como implementados. Hoje, eles cobrem reports, classes e interfaces `Z/Y`; use os fluxos de inspeção/hash/confirmação para alterações existentes.
6. Para outras famílias de objetos, só use `get_adt_discovery` e `adt_request` quando o serviço ADT e seu contrato (método, caminho, parâmetros, conteúdo, transporte, lock, ativação e verificação) forem conhecidos e validados. Nunca invente endpoint ou payload.
7. Se uma etapa necessária não estiver exposta ou não puder ser validada, pare nessa etapa e diga exatamente o que precisa ser feito manualmente. Não afirme que criou, ativou ou testou o que não foi confirmado pelo SAP.

Ao concluir, resuma objetos alterados, pacote/request, ativação e resultados de validações realmente executadas. Não libere a request CTS.
