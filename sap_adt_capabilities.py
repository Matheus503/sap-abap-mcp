"""Capability inventory for the SAP ADT MCP.

This module separates operations implemented today from the broader ABAP
object coverage planned for the adapter roadmap. It does not infer that an
SAP backend supports an operation merely because the object type exists.
"""
from __future__ import annotations

import json


OBJECT_CAPABILITIES = [
    {
        "family": "Reports ABAP",
        "object_types": ["PROG"],
        "search": "Disponivel por quickSearch no ADT.",
        "read_source": "Disponivel.",
        "create": "Report novo no namespace Z/Y.",
        "update": "Inspecao por SHA-256, confirmacao do fonte novo e pacote confirmado.",
        "activate": "Solicitada e validada pelo fluxo atual.",
        "status": "escrita implementada com escopo restrito",
        "notes": [
            "A declaracao principal precisa ser REPORT com o mesmo nome do objeto.",
            "A fonte deve ter ate 20000 caracteres.",
            "Pacote transportavel exige request CTS existente; $TMP precisa ser escolhido explicitamente.",
        ],
    },
    {
        "family": "Includes de programa",
        "object_types": ["INCL"],
        "search": "Disponivel por quickSearch no ADT.",
        "read_source": "Disponivel.",
        "create": "Ainda sem adaptador de escrita.",
        "update": "Ainda sem adaptador de escrita.",
        "activate": "Ainda sem adaptador de escrita.",
        "status": "leitura implementada",
        "notes": [],
    },
    {
        "family": "Classes e interfaces",
        "object_types": ["CLAS", "INTF"],
        "search": "Disponivel por quickSearch no ADT.",
        "read_source": "Disponivel; classes aceitam definitions, implementations, macros e testclasses.",
        "create": "Classes e interfaces Z/Y; classes aceitam includes auxiliares opcionais.",
        "update": "Fonte principal CLAS/INTF e includes CLAS, apos inspecao por hash e confirmacao do fonte novo.",
        "activate": "Solicitada e verificada por fonte, pacote e request CTS.",
        "status": "escrita implementada com escopo restrito",
        "notes": [
            "A criacao e alteracao exigem perfil local com allow_write=true.",
            "Pacote transportavel exige request CTS existente; $TMP precisa ser escolhido explicitamente.",
            "Somente objetos cliente Z/Y; o backend ainda pode recusar formatos ou servicos que variam por release.",
        ],
    },
    {
        "family": "Modulos de funcao",
        "object_types": ["FUNC"],
        "search": "Disponivel por quickSearch no ADT.",
        "read_source": "Disponivel quando function_group e informado.",
        "create": "Sem adaptador tipado; chamadas ADT de baixo nivel podem usar o servico anunciado pelo backend.",
        "update": "Sem adaptador tipado; chamadas ADT de baixo nivel podem usar o servico anunciado pelo backend.",
        "activate": "Sem adaptador tipado; requer chamadas ADT conforme o backend.",
        "status": "leitura tipada; escrita ADT de baixo nivel",
        "notes": ["FUGR pode ser pesquisado, mas nao possui fluxo tipado de leitura/escrita neste MCP."],
    },
    {
        "family": "CDS e RAP",
        "object_types": ["DDLS", "DDLX", "DCLS", "BDEF"],
        "search": "Disponivel por quickSearch no ADT.",
        "read_source": "Disponivel.",
        "create": "Sem adaptador tipado; chamadas ADT de baixo nivel podem usar o servico anunciado pelo backend.",
        "update": "Sem adaptador tipado; chamadas ADT de baixo nivel podem usar o servico anunciado pelo backend.",
        "activate": "Sem adaptador tipado; requer chamadas ADT conforme o backend.",
        "status": "leitura tipada; escrita ADT de baixo nivel",
        "notes": [],
    },
    {
        "family": "Dicionario ABAP",
        "object_types": ["TABL", "STRU"],
        "search": "Disponivel por quickSearch no ADT.",
        "read_source": "Disponivel.",
        "create": "Sem adaptador tipado; chamadas ADT de baixo nivel podem usar o servico anunciado pelo backend.",
        "update": "Sem adaptador tipado; chamadas ADT de baixo nivel podem usar o servico anunciado pelo backend.",
        "activate": "Sem adaptador tipado; requer chamadas ADT conforme o backend.",
        "status": "leitura tipada; escrita ADT de baixo nivel",
        "notes": ["Mudancas de estrutura de dados passam pelo fluxo DDIC do SAP. ADT de baixo nivel tambem pode executar endpoints com efeitos de negocio; exigir autorizacao explicita."],
    },
    {
        "family": "Outros objetos do repositorio",
        "object_types": ["FUGR", "DOMA", "DTEL", "SHLP", "ENQU", "ENHO", "SRVD", "SRVB", "DYNP"],
        "search": "A busca ADT pode retornar tipos adicionais conforme o backend.",
        "read_source": "Sem rota dedicada no mapa de fontes atual.",
        "create": "Sem adaptador tipado; usar discovery e chamada ADT de baixo nivel se o backend expuser o servico.",
        "update": "Sem adaptador tipado; usar discovery e chamada ADT de baixo nivel se o backend expuser o servico.",
        "activate": "Sem adaptador tipado; requer chamadas ADT conforme o backend.",
        "status": "inventario e adaptadores tipados pendentes; fallback ADT disponivel",
        "notes": ["A lista e inicial, nao exaustiva; o catalogo final deve ser descoberto por release e servicos ADT."],
    },
]


def list_object_capabilities() -> str:
    """Retorna a matriz implementada e o escopo dos adaptadores SAP ADT.

    A resposta descreve o codigo do MCP; nao consulta se um sistema SAP
    especifico tem o servico ADT, o tipo de objeto ou a autorizacao necessaria.
    """
    payload = {
        "schema_version": 1,
        "write_disabled_by_default": True,
        "matrix_is_backend_specific": False,
        "connection": {
            "current_authentication": "HTTP Basic com usuario e senha no cofre local do sistema operacional.",
            "not_implemented": ["OAuth2", "SSO/SAML", "Kerberos/SPNEGO", "certificado de cliente como identidade"],
        },
        "transport_policy": {
            "current": "Fornecer pacote e request CTS existente para pacotes transportaveis; $TMP e explicito.",
            "typed_create_or_release_request": "Nao implementado.",
            "raw_adt": "A ferramenta adt_request pode chamar endpoints CTS ADT se o backend e o usuario permitirem.",
        },
        "families": OBJECT_CAPABILITIES,
        "roadmap": [
            {
                "phase": 1,
                "families": ["INCL", "FUGR", "FUNC"],
                "operations": ["create", "inspect", "update", "activate", "transport", "verify"],
            },
            {
                "phase": 2,
                "families": ["DDIC", "DDLS", "DDLX", "DCLS", "BDEF", "SRVD", "SRVB"],
                "operations": ["create", "inspect", "update", "activate", "transport", "verify"],
            },
            {
                "phase": 3,
                "families": ["ENHO", "BAdI", "screens", "forms", "other ADT object types"],
                "operations": ["capability discovery", "object-specific adapters"],
            },
        ],
        "low_level_fallback": {
            "tool": "adt_request",
            "scope": "Somente caminhos /sap/bc/adt/* no ambiente SAP selecionado; GET, POST, PUT e DELETE.",
            "write_gate": "allow_write=true e confirmacao explicita vinculada a ambiente, metodo, caminho, parametros, media types e hash do corpo.",
            "responsibility": "O chamador deve seguir payload, lock, ativacao, request CTS e verificacao exigidos pelo endpoint e release SAP.",
        },
        "implementation_contract": [
            "Os adaptadores tipados usam rotas e payloads fixos por tipo; adt_request aceita somente /sap/bc/adt/* no host do perfil.",
            "Antes de escrever, confirmar ambiente, pacote, request quando aplicavel e objeto de destino.",
            "Validar a disponibilidade no sistema SAP selecionado; releases e autorizacoes variam.",
            "Uma chamada ADT direta pode alterar, ativar, remover ou executar objetos; exigir autorizacao explicita do usuario.",
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
