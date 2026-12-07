# Matriz de capacidades do SAP ABAP MCP

O conector tem adaptadores tipados para os fluxos mais comuns e uma ferramenta
ADT de baixo nível para os serviços que variam por release ou ainda não têm um
adaptador próprio. A ferramenta **list_object_capabilities** retorna este
inventário ao cliente MCP.

## Adaptadores tipados implementados

| Tipo | Pesquisa/leitura | Criar | Inspecionar/alterar | Ativar/verificar |
| --- | --- | --- | --- | --- |
| Report `PROG` | Sim | Report novo Z/Y | Hash do fonte, confirmação e pacote conferido | Sim |
| Classe `CLAS` | Sim; inclui principal e auxiliares | Classe nova Z/Y; inclui auxiliares opcionais | Hash e confirmação por fonte principal ou include | Sim |
| Interface `INTF` | Sim | Interface nova Z/Y | Hash do fonte principal e confirmação | Sim |

Nos adaptadores tipados, `allow_write=true` precisa estar habilitado no perfil
local. Para objetos em pacote transportável, informe a request CTS existente;
`$TMP` precisa ser escolhido explicitamente. A criação nunca sobrescreve um
objeto existente. As atualizações exigem pacote atual, hash e confirmação
vinculada ao conteúdo proposto.

## Acesso geral ao ADT

O MCP também expõe `get_adt_discovery` e `adt_request`. A descoberta lista os
serviços publicados pelo SAP selecionado; `adt_request` chama `GET`, `POST`,
`PUT` ou `DELETE` somente em caminhos `/sap/bc/adt/*` do mesmo ambiente.

Chamadas mutáveis exigem `allow_write=true` e uma confirmação derivada de hash
que vincula ambiente, método, caminho, parâmetros, media types e hash do corpo.
Depois de o usuário autorizar a operação, uma chamada sem confirmação retorna o
valor exigido sem enviar a requisição; repita exatamente os mesmos argumentos
com o valor `CONFIRMAR ADT <METODO> <HASH_12>`. Esse recurso permite trabalhar
com funções, DDIC, CDS/RAP, ampliações, serviços e outros endpoints ADT sem
esperar por um adaptador tipado.

A chamada de baixo nível não adivinha o payload, não controla sozinha o fluxo
de cada objeto e não garante compatibilidade entre releases. Quem a utiliza
precisa consultar a descoberta e seguir o contrato do serviço, incluindo
request, lock, ativação e verificação quando o endpoint exigir. Se o contrato ou fluxo não puder ser validado, informe que a operação precisa ser feita manualmente. O SAP ainda
aplica as autorizações do usuário e os serviços habilitados no backend.

## Limites

- O acesso geral cobre `/sap/bc/adt/*`. SAP GUI, RFC, OData e serviços fora do
  ADT precisam de outros conectores.
- A conexão atual usa HTTP Basic, com credencial armazenada no cofre local do
  sistema operacional. OAuth2, SSO/SAML, Kerberos/SPNEGO e identidade por
  certificado de cliente ainda precisam de adaptadores.
- Não há ferramentas tipadas para criar/liberar requests CTS; a chamada de
  baixo nível pode usar o serviço CTS ADT se o backend e o usuário permitirem.
- Uma chamada ADT pode alterar, ativar, remover ou executar objetos. A pessoa
  deve autorizar explicitamente cada chamada mutável; confirme o destino,
  objeto, pacote e request antes de enviá-la.
- A lista de famílias no código é um guia, não um catálogo completo do backend.

## Próximos adaptadores tipados

| Etapa | Famílias | Operações planejadas |
| --- | --- | --- |
| 1 | Includes, grupos e módulos de função | Criar, inspecionar, alterar, ativar e verificar |
| 2 | DDIC, CDS, DDLX, DCLS, BDEF, SRVD, SRVB | Fluxos por tipo e validação de dependências |
| 3 | Enhancements, BAdIs, telas, forms e outros tipos | Descoberta de capacidade e adaptadores específicos |
