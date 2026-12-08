---
name: abap-atc-check
description: Verificar ou executar uma análise ATC para objetos ABAP usando ferramentas disponíveis no MCP ou serviços ADT descobertos. Use quando a pessoa pedir ATC, checagem estática ou qualidade ABAP.
---

# Verificação ATC

1. Confirme o ambiente, o alias, o objeto ou escopo da verificação e, se necessário, a variante ATC esperada. Não deduza destino ou variante de outra conversa.
2. Faça leitura inicial do objeto e consulte `get_adt_discovery` para verificar quais serviços ADT estão publicados. Use uma ferramenta ATC dedicada se estiver disponível no MCP.
3. Para uma chamada ADT, confirme que método, endpoint, parâmetros, corpo e fluxo de execução são conhecidos e compatíveis com o backend. Nunca invente uma rota ATC nem envie payload presumido. Se a chamada alterar estado, obtenha autorização explícita e siga a confirmação exigida pelo MCP.
4. Se não houver ferramenta nem contrato ADT verificável para executar ATC, informe que a análise precisa ser iniciada manualmente no ADT ou no SAP GUI. Não simule resultado nem trate ausência de mensagens como aprovação.
5. Não corrija findings automaticamente. Se a pessoa pedir correções, apresente os objetos e mudanças planejadas, confirme pacote/request e autorização e siga o fluxo de desenvolvimento ABAP.

Quando houver execução confirmada, reporte objeto/escopo, variante, data ou identificador da execução quando retornado, severidade, mensagens e localização. Separe findings existentes de correções feitas nesta conversa.
