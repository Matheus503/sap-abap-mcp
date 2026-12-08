---
name: abap-unit-tests
description: Criar, revisar ou ajustar testes ABAP Unit para classes ABAP e, quando o backend suportar, executá-los pelo ADT. Use quando a pessoa pedir testes unitários ABAP.
---

# Testes ABAP Unit

1. Confirme o ambiente SAP da conversa e use seu alias em todas as chamadas. Se ainda não houver sessão, liste ambientes, confirme o destino e teste a conexão.
2. Identifique a classe e o comportamento a testar. Leia a definição, implementação e o include `testclasses` existente antes de propor código. Quando faltarem casos de uso ou resultados esperados, esclareça-os antes de escrever.
3. Projete testes pequenos e determinísticos para resultados, limites e erros relevantes. Respeite a release ABAP e os padrões que já aparecem no objeto; não invente APIs ou dependências de teste.
4. Para gravar, confirme DEV autorizado, pacote atual e request CTS quando aplicável. Apresente o fonte e aguarde autorização explícita. Para edição, use `inspect_abap_object_for_edit` e `update_abap_object` com `object_type="CLAS"`, `include="testclasses"`, pacote conferido, hash atual e confirmação do fonte proposto.
5. Para criar uma classe nova, use o adaptador tipado se estiver disponível e passe o include `testclasses` proposto junto com os demais fontes. Não sobrescreva objetos existentes.
6. Só execute os testes se houver ferramenta de execução ou serviço ADT descoberto com contrato validado. Não adivinhe endpoint, parâmetros ou payload. Se não houver caminho verificável, deixe claro que a execução deve ser feita manualmente no ADT/ABAP Unit.

Relate quais casos foram adicionados e diferencie testes escritos de testes efetivamente executados. Informe falhas e resultados observados sem declarar sucesso quando a execução não ocorreu.
