#!/usr/bin/env python3
"""
sap_adt_mcp_write.py - MCP SAP ADT com adaptadores ABAP e chamada direta de ADT.

Esta extensao adiciona adaptadores tipados para reports, classes e interfaces Z/Y,
mais `adt_request` para endpoints em `/sap/bc/adt/*` publicados pelo ambiente.
Chamadas mutaveis de baixo nivel exigem `allow_write=true` e confirmacao vinculada
ao metodo e caminho exatos. O chamador segue o contrato ADT especifico do backend.

Operacoes mutaveis exigem `allow_write=true`. O cadastro local via `configure`
habilita essa opcao; perfis criados por `save_environment` a mantem desabilitada
por padrao. As autorizacoes SAP e confirmacoes de cada operacao continuam exigidas.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from urllib.parse import unquote
import requests
import sap_adt_mcp as ro

MAX_SOURCE_CHARS = 20000


def _validate_package(value: str) -> str:
    package = (value or "").strip().upper()
    if not re.fullmatch(r"(?:\$TMP|[A-Z0-9_/]{1,30})", package):
        raise ro.AdtError("Pacote invalido. Informe um package SAP valido com ate 30 caracteres.")
    return package


def _validate_transport_request(value: str) -> str:
    request = (value or "").strip().upper()
    if request and not re.fullmatch(r"[A-Z0-9]{1,20}", request):
        raise ro.AdtError("Request invalida. Informe o numero CTS sem espacos ou caracteres especiais.")
    return request


def _transport_for_package(package: str, transport_request: str) -> str:
    package_name = (package or "").strip().upper()
    request = _validate_transport_request(transport_request)
    if not package_name:
        raise ro.AdtError("Nao foi possivel confirmar o pacote SAP do objeto. Nenhuma alteracao foi feita.")
    if package_name in {"$TMP", "TMP"}:
        if request:
            raise ro.AdtError("O objeto esta em $TMP e nao usa request de transporte. Remova transport_request.")
        return ""
    if not request:
        raise ro.AdtError(
            f"O pacote {package_name} e transportavel. Informe transport_request com uma request CTS aberta e autorizada."
        )
    return request


def _confirm_object_package(metadata: dict, requested_package: str, object_name: str) -> str:
    actual = (metadata.get("package") or "").strip().upper()
    requested = _validate_package(requested_package)
    if not actual:
        raise ro.AdtError(f"Nao foi possivel confirmar o pacote atual de {object_name}.")
    if requested != actual:
        raise ro.AdtError(
            f"O pacote informado ({requested}) nao corresponde ao pacote atual de {object_name} ({actual}). "
            "Nenhuma alteracao foi feita."
        )
    return actual


def _write_request(method: str, path: str, *, params: dict | None = None,
                   data: str = "", content_type: str | None = None,
                   accept: str = "application/vnd.sap.as+xml") -> requests.Response:
    """Executa ADT mutavel preservando cookies, CSRF e sessao stateful."""
    c = ro.client()
    if c._auth_failed:
        raise ro.AdtError(ro.AUTH_LOCK_MSG)

    # ADT LOCK/PUT/UNLOCK devem compartilhar a sessao HTTP e usar o modo stateful.
    # Buscar o CSRF com o mesmo cabecalho de sessao evita token de sessao diferente.
    if not c._csrf:
        fetch_headers = {
            "x-csrf-token": "fetch",
            "Accept": "application/atomsvc+xml",
            "X-sap-adt-sessiontype": "stateful",
        }
        fetch = c._send("GET", "/sap/bc/adt/discovery", None, fetch_headers)
        ro._raise_for(fetch)
        c._csrf = fetch.headers.get("x-csrf-token")
        if not c._csrf:
            raise ro.AdtError("SAP nao retornou token CSRF para a sessao ADT stateful.")

    headers = {
        "x-csrf-token": c._csrf or "",
        "Accept": accept,
        "X-sap-adt-sessiontype": "stateful",
    }
    # Para LOCK/UNLOCK, nao envie Content-Type se o corpo esta vazio. O endpoint
    # ADT rejeita application/xml em alguns S/4; a resposta de LOCK e application/vnd.sap.as+xml.
    if content_type and data != "":
        headers["Content-Type"] = content_type

    for attempt in (1, 2):
        if c._auth_failed:
            raise ro.AdtError(ro.AUTH_LOCK_MSG)
        response = c.s.request(
            method,
            c.base + path,
            params=c._params(params),
            headers=headers,
            data=data,
            timeout=ro.TIMEOUT,
        )
        if response.status_code == 401:
            c._auth_failed = True
            raise ro.AdtError(
                f"HTTP 401: autenticacao recusada pelo SAP. {ro.AUTH_LOCK_MSG}"
            )
        if (response.status_code == 403 and attempt == 1 and
                response.headers.get("x-csrf-token", "").lower() == "required"):
            # Renovar dentro da mesma sessao stateful e manter cookies da requests.Session.
            fetch = c._send("GET", "/sap/bc/adt/discovery", None, {
                "x-csrf-token": "fetch",
                "Accept": "application/atomsvc+xml",
                "X-sap-adt-sessiontype": "stateful",
            })
            ro._raise_for(fetch)
            c._csrf = fetch.headers.get("x-csrf-token")
            headers["x-csrf-token"] = c._csrf or ""
            continue
        ro._raise_for(response)
        return response
    raise ro.AdtError("Falha ao renovar CSRF token para operacao de escrita.")


def _program_exists(name: str) -> bool:
    """Pesquisa nome exato no repositÃ³rio para nunca sobrescrever um report."""
    xml = ro.client().get(
        "/sap/bc/adt/repository/informationsystem/search",
        accept="application/xml",
        params={
            "operation": "quickSearch",
            "query": name,
            "maxResults": "200",
            "objectType": "PROG",
        },
    )
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)
    for node in root.iter():
        if node.tag.split("}")[-1] != "objectReference":
            continue
        obj_name = node.attrib.get("{http://www.sap.com/adt/core}name", "").upper()
        obj_type = node.attrib.get("{http://www.sap.com/adt/core}type", "").upper()
        if obj_name == name and (not obj_type or obj_type.startswith("PROG")):
            return True
    return False


def _extract_lock_handle(text: str) -> str:
    # Formato devolvido pelo ADT para operaÃ§Ãµes LOCK; ignora diferenÃ§as de caixa.
    match = re.search(r"<LOCK_HANDLE>\s*([^<\s]+)\s*</LOCK_HANDLE>", text, re.IGNORECASE)
    if match:
        return match.group(1)
    # Alternativa XML: aceita tag com namespace.
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(text)
        for node in root.iter():
            if node.tag.split("}")[-1].upper() == "LOCK_HANDLE" and node.text:
                return node.text.strip()
    except ET.ParseError:
        pass
    raise ro.AdtError(
        "O SAP nÃ£o retornou LOCK_HANDLE apÃ³s a criaÃ§Ã£o. O report pode ter sido criado, "
        "mas o fonte nÃ£o foi gravado. Consulte SE38/ADT antes de tentar novamente."
    )


def _activation_result(text: str) -> tuple[bool, str]:
    if re.search(r'activationExecuted\s*=\s*["\']true["\']', text, re.IGNORECASE):
        return True, "SAP confirmou activationExecuted=true."
    messages = re.findall(
        r"<(?:\w+:)?shortText\b[^>]*>(.*?)</(?:\w+:)?shortText>",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    clean = [re.sub(r"<[^>]+>", "", html.unescape(m)).strip() for m in messages]
    clean = [m for m in clean if m]
    if clean:
        return False, "Mensagens de ativaÃ§Ã£o do SAP: " + " | ".join(clean[:10])
    return False, "O SAP respondeu Ã  solicitaÃ§Ã£o, mas nÃ£o confirmou ativaÃ§Ã£o bem-sucedida. " \
                   "Verifique o estado do objeto no ADT/SE38 antes de repetir."


def create_abap_program(name: str, description: str, source: str, package: str,
                        transport_request: str = "") -> str:
    """Cria um report ABAP novo no pacote indicado e solicita ativaÃ§Ã£o.

    RestriÃ§Ãµes: somente nomes Z*/Y*, apenas objeto novo, código deve começar por
    REPORT <mesmo_nome>. Pacotes transportáveis exigem request CTS existente.
    Não atualiza objeto existente.
    Requer allow_write=true no perfil local do ambiente selecionado.

    Args:
        package: Required SAP package where the new report will be created.
        transport_request: Existing CTS request number, required for transportable packages; do not pass a child task.
    """
    _require_write_enabled()

    object_name = (name or "").strip().upper()
    desc = (description or "").strip()
    code = (source or "").strip() + "\n"
    target_package = _validate_package(package)
    transport = _transport_for_package(target_package, transport_request)

    if not re.fullmatch(r"[ZY][A-Z0-9_]{1,29}", object_name):
        raise ro.AdtError(
            "Nome invÃ¡lido. Use um nome de report ABAP Z*/Y* com atÃ© 30 caracteres, "
            "por exemplo Z_MCP_TESTE_01."
        )
    if not desc or len(desc) > 70:
        raise ro.AdtError("A descriÃ§Ã£o precisa conter de 1 a 70 caracteres.")
    if not code.strip() or len(code) > MAX_SOURCE_CHARS:
        raise ro.AdtError(f"O fonte deve ter entre 1 e {MAX_SOURCE_CHARS} caracteres.")
    report_match = re.search(r"(?im)^\s*REPORT\s+([A-Z0-9_/]+)\s*\.", code)
    if not report_match or report_match.group(1).upper() != object_name:
        raise ro.AdtError(
            f"O fonte deve conter REPORT {object_name}. como declaraÃ§Ã£o REPORT principal."
        )

    if _program_exists(object_name):
        raise ro.AdtError(
            f"O objeto {object_name} jÃ¡ existe. Por seguranÃ§a, create_abap_program "
            "nunca sobrescreve um objeto existente. Escolha outro nome ou trate a alteraÃ§Ã£o separadamente."
        )

    stages: list[str] = []
    object_uri = f"/sap/bc/adt/programs/programs/{object_name.lower()}"
    active_profile = ro.current_profile()
    responsible = active_profile.get("username", "").strip().upper()
    language = active_profile.get("language", "EN").strip().upper() or "EN"

    creation_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<program:abapProgram xmlns:program="http://www.sap.com/adt/programs/programs" '
        'xmlns:adtcore="http://www.sap.com/adt/core" '
        f'adtcore:type="PROG/P" adtcore:description="{html.escape(desc, quote=True)}" '
        f'adtcore:language="{html.escape(language, quote=True)}" '
        f'adtcore:name="{object_name}" '
        f'adtcore:masterLanguage="{html.escape(language, quote=True)}" '
        f'adtcore:responsible="{html.escape(responsible, quote=True)}">'
        f'<adtcore:packageRef adtcore:name="{html.escape(target_package, quote=True)}"/>'
        '</program:abapProgram>'
    )

    try:
        # 1. Criar o objeto no pacote solicitado e associar a request, se informada.
        _write_request(
            "POST", "/sap/bc/adt/programs/programs",
            params={"corrNr": transport} if transport else None,
            data=creation_xml,
            content_type="application/vnd.sap.adt.programs.programs+xml; charset=utf-8",
            accept="application/vnd.sap.adt.programs.programs+xml",
        )
        stages.append(f"Objeto PROG/P {object_name} criado no pacote {target_package}.")

        # 2. Obter lock para escrita.
        lock_response = _write_request(
            "POST", object_uri,
            params={"_action": "LOCK", "accessMode": "MODIFY", **({"corrNr": transport} if transport else {})},
            data="",
            # No corpo vazio, omita Content-Type; ADT retorna o lock no formato SAP AS XML.
            content_type=None,
            accept="application/vnd.sap.as+xml",
        )
        lock_handle = _extract_lock_handle(lock_response.text)
        stages.append("Lock de ediÃ§Ã£o obtido.")

        # 3. Gravar fonte com o lock; garantir tentativa de unlock mesmo em erro.
        source_saved = False
        unlock_error: str | None = None
        try:
            _write_request(
                "PUT", f"{object_uri}/source/main",
                params={"lockHandle": lock_handle, **({"corrNr": transport} if transport else {})},
                data=code,
                content_type="text/plain; charset=utf-8",
                accept="text/plain",
            )
            source_saved = True
            stages.append("Fonte ABAP gravado.")
        finally:
            try:
                _write_request(
                    "POST", object_uri,
                    params={"_action": "UNLOCK", "lockHandle": lock_handle},
                    data="",
                    content_type=None,
                    accept="application/vnd.sap.as+xml",
                )
                stages.append("Lock liberado.")
            except Exception as e:  # informa possÃ­vel lock residual; nÃ£o esconde erro anterior
                unlock_error = str(e)
                stages.append("ATENÃ‡ÃƒO: nÃ£o foi possÃ­vel confirmar a liberaÃ§Ã£o do lock.")

        if not source_saved:
            suffix = f" Detalhe do unlock: {unlock_error}" if unlock_error else ""
            raise ro.AdtError("; ".join(stages) + suffix)
        if unlock_error:
            raise ro.AdtError(
                "; ".join(stages) + f" Detalhe: {unlock_error}. Confira o lock no ADT antes de repetir."
            )

        # 4. Solicitar ativaÃ§Ã£o e sÃ³ declarar sucesso se o SAP confirmar.
        activation_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<adtcore:objectReferences xmlns:adtcore="http://www.sap.com/adt/core">'
            f'<adtcore:objectReference adtcore:uri="{object_uri}" '
            f'adtcore:name="{object_name}"/>'
            '</adtcore:objectReferences>'
        )
        activation = _write_request(
            "POST", "/sap/bc/adt/activation",
            params={"method": "activate", "preauditRequested": "true"},
            data=activation_xml,
            content_type="application/xml; charset=utf-8",
            accept="application/xml",
        )
        activated_flag, activation_detail = _activation_result(activation.text)
        if activated_flag:
            stages.append("A resposta de ativaÃ§Ã£o indica activationExecuted=true.")
        else:
            stages.append("A resposta de ativaÃ§Ã£o nÃ£o confirmou execution: " + activation_detail)

        # NÃ£o confiar apenas no HTTP 200 nem no atributo activationExecuted.
        # Consultar explicitamente a versÃ£o ativa e comparar o fonte persistido.
        try:
            active_source = ro.client().get(
                f"{object_uri}/source/main",
                accept="text/plain",
                params={"version": "active"},
            )
        except Exception as verify_error:
            raise ro.AdtError(
                "O objeto e o fonte foram gravados, mas nÃ£o foi possÃ­vel verificar a versÃ£o ativa. "
                f"Resposta de ativaÃ§Ã£o: {activation_detail}. VerificaÃ§Ã£o: {verify_error}. "
                "Consulte o objeto na SE38/ADT antes de tentar novamente."
            ) from verify_error

        def _normalized_source(value: str) -> str:
            return "\n".join(line.rstrip() for line in value.replace("\r\n", "\n").replace("\r", "\n").splitlines()).strip()

        if _normalized_source(active_source) != _normalized_source(code):
            raise ro.AdtError(
                "O SAP nÃ£o retornou na versÃ£o ativa o mesmo fonte que foi enviado. "
                f"Resposta de ativaÃ§Ã£o: {activation_detail}. "
                "O objeto pode existir com fonte inativo ou diferente; confira no ADT/SE38 antes de repetir."
            )

        stages.append("VerificaÃ§Ã£o confirmada: o fonte recuperado com version=active corresponde ao enviado.")
        return (
            f"SUCESSO: {object_name} criado, fonte gravado e confirmado na versÃ£o ativa.\n"
            f"Pacote: {target_package}.\n"
            + (f"Request CTS: {transport}.\n" if transport else "")
            + f"URI: {object_uri}\nEtapas: " + " | ".join(stages)
        )

    except Exception as e:
        # Nunca declara sucesso falso. NÃ£o hÃ¡ tentativa automÃ¡tica de excluir/reverter shell/fonte.
        detail = str(e)
        if stages:
            return (
                f"ERRO/PARCIAL para {object_name}. NÃ£o foi confirmado sucesso completo.\n"
                f"Etapas registradas: " + " | ".join(stages) + f"\nDetalhe: {detail}\n"
                "NÃ£o repita a criaÃ§Ã£o atÃ© consultar o objeto no SAP (search_objects/SE38), "
                "pois uma etapa anterior pode ter persistido."
            )
        if isinstance(e, ro.AdtError):
            raise
        raise ro.AdtError(f"Falha durante criaÃ§Ã£o de {object_name}: {detail}") from e



def _program_metadata(name: str) -> dict | None:
    """Retorna metadados do programa encontrado pela busca ADT exata."""
    import xml.etree.ElementTree as ET
    xml = ro.client().get(
        "/sap/bc/adt/repository/informationsystem/search",
        accept="application/xml",
        params={
            "operation": "quickSearch",
            "query": name,
            "maxResults": "200",
            "objectType": "PROG",
        },
    )
    root = ET.fromstring(xml)
    ns = "http://www.sap.com/adt/core"
    for node in root.iter():
        if node.tag.split("}")[-1] != "objectReference":
            continue
        obj_name = node.attrib.get(f"{{{ns}}}name", "").upper()
        obj_type = node.attrib.get(f"{{{ns}}}type", "").upper()
        if obj_name == name and (not obj_type or obj_type.startswith("PROG")):
            return {
                "name": obj_name,
                "type": obj_type,
                "package": node.attrib.get(f"{{{ns}}}packageName", "").strip(),
                "uri": node.attrib.get(f"{{{ns}}}uri", "").strip(),
            }
    return None


def _normalized_source(value: str) -> str:
    return "\n".join(line.rstrip() for line in value.replace("\r\n", "\n").replace("\r", "\n").splitlines()).strip()


def _validate_report_source(object_name: str, source: str) -> str:
    code = (source or "").strip() + "\n"
    report_match = re.search(r"(?im)^\s*REPORT\s+([A-Z0-9_/]+)\s*\.", code)
    if not report_match or report_match.group(1).upper() != object_name:
        raise ro.AdtError(
            f"O fonte deve conter REPORT {object_name}. como declaracao REPORT principal."
        )
    if not code.strip() or len(code) > MAX_SOURCE_CHARS:
        raise ro.AdtError(f"O fonte deve ter entre 1 e {MAX_SOURCE_CHARS} caracteres.")
    return code


def _lock_write_sources(object_uri: str, source_parts: list[tuple[str, str]],
                        stages: list[str], transport_request: str = "",
                        expected_sources: dict[str, str] | None = None) -> None:
    """Bloqueia um objeto, revalida hashes opcionais, grava fontes e libera o lock."""
    if not source_parts:
        raise ro.AdtError("Nenhum trecho de fonte foi informado para gravacao.")
    lock_response = _write_request(
        "POST", object_uri,
        params={"_action": "LOCK", "accessMode": "MODIFY",
                **({"corrNr": transport_request} if transport_request else {})},
        data="",
        content_type=None,
        accept="application/vnd.sap.as+xml",
    )
    lock_handle = _extract_lock_handle(lock_response.text)
    stages.append("Lock de edicao obtido.")

    write_error: Exception | None = None
    unlock_error: str | None = None
    try:
        for source_uri, expected_hash in (expected_sources or {}).items():
            locked_source = _write_request(
                "GET", source_uri, accept="text/plain"
            ).text
            locked_hash = _source_sha256(locked_source)
            if locked_hash.lower() != expected_hash.lower():
                raise ro.AdtError(
                    f"O fonte em {source_uri} mudou antes do lock ser obtido. "
                    "Nenhum fonte foi enviado; inspecione novamente."
                )
            stages.append(f"Hash atual revalidado sob lock: {source_uri}.")
        for source_uri, code in source_parts:
            _write_request(
                "PUT", source_uri,
                params={"lockHandle": lock_handle,
                        **({"corrNr": transport_request} if transport_request else {})},
                data=code,
                content_type="text/plain; charset=utf-8",
                accept="text/plain",
            )
            stages.append(f"Fonte gravado: {source_uri}.")
    except Exception as exc:
        write_error = exc
    finally:
        try:
            _write_request(
                "POST", object_uri,
                params={"_action": "UNLOCK", "lockHandle": lock_handle},
                data="",
                content_type=None,
                accept="application/vnd.sap.as+xml",
            )
            stages.append("Lock liberado.")
        except Exception as e:
            unlock_error = str(e)
            stages.append("ATENCAO: nao foi possivel confirmar a liberacao do lock.")
    if write_error:
        suffix = f" Detalhe do unlock: {unlock_error}" if unlock_error else ""
        raise ro.AdtError(f"Falha ao gravar fonte: {write_error}. " + "; ".join(stages) + suffix) from write_error
    if unlock_error:
        raise ro.AdtError("; ".join(stages) + f" Detalhe: {unlock_error}. Confira o lock antes de prosseguir.")


def _lock_write_unlock(object_uri: str, code: str, stages: list[str],
                       transport_request: str = "",
                       expected_current_sha256: str | None = None) -> None:
    """Bloqueia, grava e libera a fonte principal de um objeto."""
    source_uri = f"{object_uri}/source/main"
    _lock_write_sources(
        object_uri, [(source_uri, code)], stages, transport_request,
        {source_uri: expected_current_sha256} if expected_current_sha256 else None,
    )


def _activate_sources_and_verify(object_name: str, object_uri: str,
                                 source_parts: list[tuple[str, str]],
                                 stages: list[str]) -> str:
    activation_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<adtcore:objectReferences xmlns:adtcore="http://www.sap.com/adt/core">'
        f'<adtcore:objectReference adtcore:uri="{object_uri}" '
        f'adtcore:name="{object_name}"/>'
        '</adtcore:objectReferences>'
    )
    activation = _write_request(
        "POST", "/sap/bc/adt/activation",
        params={"method": "activate", "preauditRequested": "true"},
        data=activation_xml,
        content_type="application/xml; charset=utf-8",
        accept="application/xml",
    )
    activated_flag, activation_detail = _activation_result(activation.text)
    if activated_flag:
        stages.append("SAP retornou activationExecuted=true.")
    else:
        stages.append("A ativacao nao foi confirmada: " + activation_detail)

    for source_uri, code in source_parts:
        try:
            active_source = ro.client().get(
                source_uri,
                accept="text/plain",
                params={"version": "active"},
            )
        except Exception as verify_error:
            raise ro.AdtError(
                f"O fonte foi enviado, mas nao foi possivel verificar a versao ativa de {source_uri}. "
                f"Ativacao: {activation_detail}. Verificacao: {verify_error}. "
                "Consulte o objeto no ADT antes de tentar novamente."
            ) from verify_error

        if _normalized_source(active_source) != _normalized_source(code):
            raise ro.AdtError(
                f"O SAP nao retornou na versao ativa o mesmo fonte de {source_uri}. "
                f"Ativacao: {activation_detail}. O fonte pode estar salvo, mas inativo/diferente; "
                "confira no ADT antes de tentar novamente."
            )
        stages.append(f"Versao ativa verificada: {source_uri}.")
    return (
        f"SUCESSO: {object_name}; fonte gravado e confirmado na versao ativa.\n"
        f"URI: {object_uri}\nEtapas: " + " | ".join(stages)
    )


def _activate_and_verify(object_name: str, object_uri: str, code: str,
                         stages: list[str]) -> str:
    """Compatibilidade com o fluxo existente de reports: verifica source/main."""
    return _activate_sources_and_verify(
        object_name, object_uri, [(f"{object_uri}/source/main", code)], stages
    )


# -------------------- ABAP OO: classes e interfaces --------------------
def _validate_custom_object_name(name: str) -> str:
    obj = (name or "").strip().upper()
    if not re.fullmatch(r"[ZY][A-Z0-9_]{1,29}", obj):
        raise ro.AdtError("Use um nome de objeto cliente Z*/Y* com ate 30 caracteres.")
    return obj


def _object_uri(object_type: str, name: str) -> str:
    base = {
        "CLAS": "/sap/bc/adt/oo/classes",
        "INTF": "/sap/bc/adt/oo/interfaces",
    }.get(object_type)
    if not base:
        raise ro.AdtError(f"Tipo OO nao suportado neste adaptador: {object_type}.")
    return f"{base}/{ro._enc(name)}"


def _repository_object_metadata(name: str, object_type: str) -> dict | None:
    """Pesquisa metadados exatos de CLAS/INTF sem confiar em URI fornecida pelo modelo."""
    import xml.etree.ElementTree as ET

    xml = ro.client().get(
        "/sap/bc/adt/repository/informationsystem/search",
        accept="application/xml",
        params={
            "operation": "quickSearch",
            "query": name,
            "maxResults": "200",
            "objectType": object_type,
        },
    )
    root = ET.fromstring(xml)
    ns = "http://www.sap.com/adt/core"
    for node in root.iter():
        if node.tag.split("}")[-1] != "objectReference":
            continue
        obj_name = node.attrib.get(f"{{{ns}}}name", "").upper()
        obj_type = node.attrib.get(f"{{{ns}}}type", "").upper()
        if obj_name != name or not obj_type.startswith(object_type):
            continue
        return {
            "name": obj_name,
            "type": obj_type,
            "package": node.attrib.get(f"{{{ns}}}packageName", "").strip(),
            "uri": node.attrib.get(f"{{{ns}}}uri", "").strip(),
        }
    return None


def _source_uri_for_oo(object_type: str, object_uri: str, include: str = "main") -> str:
    part = (include or "main").strip().lower()
    if object_type == "INTF":
        if part != "main":
            raise ro.AdtError("Interfaces suportam somente include='main'.")
        return f"{object_uri}/source/main"
    if object_type != "CLAS":
        raise ro.AdtError(f"Tipo OO nao suportado neste adaptador: {object_type}.")
    if part == "main":
        return f"{object_uri}/source/main"
    if part not in ro.CLASS_INCLUDES:
        raise ro.AdtError(f"Include de classe invalido. Use main ou um de: {sorted(ro.CLASS_INCLUDES)}")
    return f"{object_uri}/includes/{part}"


def _validate_oo_source(object_type: str, object_name: str, source: str,
                        include: str = "main") -> str:
    code = (source or "").strip() + "\n"
    max_chars = max(1, int(ro.MAX_CHARS))
    if not code.strip() or len(code) > max_chars:
        raise ro.AdtError(f"O fonte deve ter entre 1 e {max_chars} caracteres.")
    part = (include or "main").strip().lower()
    if part != "main":
        return code
    if object_type == "CLAS":
        declaration = rf"(?im)^\s*CLASS\s+{re.escape(object_name)}\s+DEFINITION\b"
        if not re.search(declaration, code) or not re.search(r"(?im)^\s*ENDCLASS\s*\.", code):
            raise ro.AdtError(
                f"O fonte principal da classe deve conter CLASS {object_name} DEFINITION e ENDCLASS."
            )
    elif object_type == "INTF":
        declaration = rf"(?im)^\s*INTERFACE\s+{re.escape(object_name)}\b"
        if not re.search(declaration, code) or not re.search(r"(?im)^\s*ENDINTERFACE\s*\.", code):
            raise ro.AdtError(
                f"O fonte da interface deve conter INTERFACE {object_name} e ENDINTERFACE."
            )
    else:
        raise ro.AdtError(f"Tipo OO nao suportado neste adaptador: {object_type}.")
    return code


def _create_oo_object(object_type: str, name: str, description: str, source: str,
                      package: str, transport_request: str = "",
                      local_definitions: str = "", local_implementations: str = "",
                      macros: str = "", testclasses: str = "") -> str:
    _require_write_enabled()
    object_name = _validate_custom_object_name(name)
    desc = (description or "").strip()
    if not desc or len(desc) > 60:
        raise ro.AdtError("A descricao precisa conter de 1 a 60 caracteres.")
    target_package = _validate_package(package)
    transport = _transport_for_package(target_package, transport_request)
    main_source = _validate_oo_source(object_type, object_name, source)
    if object_type == "INTF" and any((local_definitions, local_implementations, macros, testclasses)):
        raise ro.AdtError("Includes auxiliares sao exclusivos de classes ABAP.")

    if _repository_object_metadata(object_name, object_type):
        raise ro.AdtError(
            f"O objeto {object_name} ({object_type}) ja existe. A criacao nunca sobrescreve objeto existente."
        )

    active_profile = ro.current_profile()
    language = (active_profile.get("language") or "EN").strip().upper() or "EN"
    responsible = (active_profile.get("username") or "").strip().upper()
    object_uri = _object_uri(object_type, object_name)
    if object_type == "CLAS":
        collection = "/sap/bc/adt/oo/classes"
        root = "class:abapClass"
        namespace = "class"
        object_kind = "CLAS/OC"
        content_type = "application/vnd.sap.adt.oo.classes.v2+xml; charset=utf-8"
        accept = "application/vnd.sap.adt.oo.classes.v2+xml"
    elif object_type == "INTF":
        collection = "/sap/bc/adt/oo/interfaces"
        root = "intf:abapInterface"
        namespace = "intf"
        object_kind = "INTF/OI"
        content_type = "application/vnd.sap.adt.oo.interfaces.v2+xml; charset=utf-8"
        accept = "application/vnd.sap.adt.oo.interfaces.v2+xml"
    else:
        raise ro.AdtError(f"Tipo OO nao suportado neste adaptador: {object_type}.")

    creation_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<{root} xmlns:{namespace}="http://www.sap.com/adt/oo/{"classes" if object_type == "CLAS" else "interfaces"}" '
        'xmlns:adtcore="http://www.sap.com/adt/core" '
        f'adtcore:type="{object_kind}" adtcore:description="{html.escape(desc, quote=True)}" '
        f'adtcore:language="{html.escape(language, quote=True)}" '
        f'adtcore:name="{object_name}" adtcore:masterLanguage="{html.escape(language, quote=True)}" '
        f'adtcore:responsible="{html.escape(responsible, quote=True)}">'
        f'<adtcore:packageRef adtcore:name="{html.escape(target_package, quote=True)}"/>'
        f'</{root}>'
    )

    extra_sources = []
    if object_type == "CLAS":
        for include, code in (
            ("definitions", local_definitions),
            ("implementations", local_implementations),
            ("macros", macros),
            ("testclasses", testclasses),
        ):
            if code and code.strip():
                extra_sources.append((
                    _source_uri_for_oo(object_type, object_uri, include),
                    _validate_oo_source(object_type, object_name, code, include),
                ))
    source_parts = [(_source_uri_for_oo(object_type, object_uri), main_source), *extra_sources]
    stages: list[str] = []
    creation_attempted = False
    try:
        creation_attempted = True
        _write_request(
            "POST", collection,
            params={"corrNr": transport} if transport else None,
            data=creation_xml,
            content_type=content_type,
            accept=accept,
        )
        stages.append(f"Objeto {object_type} {object_name} criado no pacote {target_package}.")
        _lock_write_sources(object_uri, source_parts, stages, transport)
        _activate_sources_and_verify(object_name, object_uri, source_parts, stages)
        return (
            f"SUCESSO: {object_type} {object_name} criado, gravado, ativado e verificado.\n"
            f"Pacote: {target_package}.\n"
            + (f"Request CTS: {transport}.\n" if transport else "")
            + f"URI: {object_uri}\nEtapas: " + " | ".join(stages)
        )
    except Exception as exc:
        if stages or creation_attempted:
            return (
                f"ERRO/PARCIAL para {object_type} {object_name}; o sucesso nao foi confirmado.\n"
                f"Etapas: {' | '.join(stages) or 'A tentativa de criacao foi enviada ao SAP.'}\n"
                f"Detalhe: {exc}\nConsulte o objeto no ADT antes de repetir, pois uma etapa pode ter persistido."
            )
        if isinstance(exc, ro.AdtError):
            raise
        raise ro.AdtError(f"Falha durante a criacao de {object_type} {object_name}: {exc}") from exc


def create_abap_class(name: str, description: str, source: str, package: str,
                      transport_request: str = "", local_definitions: str = "",
                      local_implementations: str = "", macros: str = "",
                      testclasses: str = "") -> str:
    """Cria classe ABAP Z/Y, grava seus fontes e ativa o objeto.

    Args:
        name: Nome novo Z/Y, com no maximo 30 caracteres.
        description: Descricao curta de 1 a 60 caracteres.
        source: Fonte principal, com CLASS <nome> DEFINITION e ENDCLASS.
        package: Pacote SAP de destino; use $TMP apenas se quiser objeto local.
        transport_request: Request CTS existente, obrigatoria para pacote transportavel.
        local_definitions: Fonte opcional do include definitions da classe.
        local_implementations: Fonte opcional do include implementations da classe.
        macros: Fonte opcional do include macros da classe.
        testclasses: Fonte opcional do include testclasses da classe.
    """
    return _create_oo_object(
        "CLAS", name, description, source, package, transport_request,
        local_definitions, local_implementations, macros, testclasses,
    )


def create_abap_interface(name: str, description: str, source: str, package: str,
                          transport_request: str = "") -> str:
    """Cria e ativa uma interface ABAP Z/Y por ADT, sem sobrescrever objetos.

    Args:
        name: Nome novo Z/Y, com no maximo 30 caracteres.
        description: Descricao curta de 1 a 60 caracteres.
        source: Fonte com INTERFACE <nome> e ENDINTERFACE.
        package: Pacote SAP de destino; use $TMP apenas se quiser objeto local.
        transport_request: Request CTS existente, obrigatoria para pacote transportavel.
    """
    return _create_oo_object("INTF", name, description, source, package, transport_request)


def inspect_abap_object_for_edit(name: str, object_type: str,
                                 include: str = "main") -> str:
    """Inspeciona fonte CLAS/INTF e retorna hash para preparar uma atualizacao.

    Args:
        name: Nome do objeto Z/Y existente.
        object_type: CLAS ou INTF.
        include: main ou um include CLAS: definitions, implementations, macros, testclasses.
    """
    _require_write_enabled()
    object_name = _validate_custom_object_name(name)
    type_name = (object_type or "").strip().upper().split("/")[0]
    if type_name not in {"CLAS", "INTF"}:
        raise ro.AdtError("object_type deve ser CLAS ou INTF.")
    metadata = _repository_object_metadata(object_name, type_name)
    if not metadata:
        raise ro.AdtError(f"{type_name} {object_name} nao encontrado.")
    object_uri = _object_uri(type_name, object_name)
    include_name = (include or "main").strip().lower()
    source_uri = _source_uri_for_oo(type_name, object_uri, include_name)
    current = ro.client().get(source_uri, accept="text/plain")
    digest = _source_sha256(current)
    return (
        f"INSPECAO: {type_name} {object_name} ({include_name})\n"
        f"Pacote: {metadata.get('package') or 'desconhecido'}\n"
        f"URI: {source_uri}\nSHA256 do fonte atual: {digest}\n"
        "Nenhuma alteracao foi feita. Para atualizar, informe este hash como "
        "expected_current_sha256 e confirme o hash do novo fonte no formato "
        f"'CONFIRMAR ALTERACAO {type_name} {object_name} <SHA256_NOVO_12_CARACTERES>'. "
        "A request CTS existente e obrigatoria para pacote transportavel."
    )


def update_abap_object(name: str, object_type: str, source: str,
                       expected_current_sha256: str, confirmation: str,
                       package: str, transport_request: str = "",
                       include: str = "main") -> str:
    """Atualiza fonte de CLAS/INTF com hash do estado atual e confirmacao do fonte novo.

    Args:
        name: Nome do objeto Z/Y existente.
        object_type: CLAS ou INTF.
        source: Conteudo completo da fonte ou include selecionado.
        expected_current_sha256: Hash retornado por inspect_abap_object_for_edit.
        confirmation: CONFIRMAR ALTERACAO <TIPO> <NOME> <12 primeiros caracteres do hash novo>.
        package: Deve corresponder ao pacote SAP atual do objeto.
        transport_request: Request CTS existente, obrigatoria para pacote transportavel.
        include: main ou um include CLAS: definitions, implementations, macros, testclasses.
    """
    _require_write_enabled()
    object_name = _validate_custom_object_name(name)
    type_name = (object_type or "").strip().upper().split("/")[0]
    if type_name not in {"CLAS", "INTF"}:
        raise ro.AdtError("object_type deve ser CLAS ou INTF.")
    metadata = _repository_object_metadata(object_name, type_name)
    if not metadata:
        raise ro.AdtError(f"{type_name} {object_name} nao encontrado; use a ferramenta de criacao para novo objeto.")
    current_package = _confirm_object_package(metadata, package, object_name)
    transport = _transport_for_package(current_package, transport_request)
    object_uri = _object_uri(type_name, object_name)
    include_name = (include or "main").strip().lower()
    source_uri = _source_uri_for_oo(type_name, object_uri, include_name)
    code = _validate_oo_source(type_name, object_name, source, include_name)
    current = ro.client().get(source_uri, accept="text/plain")
    actual_hash = _source_sha256(current)
    if not expected_current_sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_current_sha256.strip()):
        raise ro.AdtError("Informe expected_current_sha256 com o hash retornado pela inspecao.")
    if actual_hash.lower() != expected_current_sha256.strip().lower():
        raise ro.AdtError("O fonte mudou desde a inspecao. Nenhuma alteracao feita; inspecione novamente.")
    new_hash = _source_sha256(code)
    expected_confirmation = f"CONFIRMAR ALTERACAO {type_name} {object_name} {new_hash[:12]}"
    if (confirmation or "").strip().upper() != expected_confirmation.upper():
        raise ro.AdtError(
            "Confirmacao ausente ou nao corresponde ao conteudo proposto. "
            f"Para autorizar exatamente este fonte, informe: {expected_confirmation}"
        )
    if actual_hash == new_hash:
        return f"NENHUMA ALTERACAO: o fonte de {type_name} {object_name} ja corresponde ao conteudo proposto."

    stages = [f"Fonte anterior conferido por SHA256 ({actual_hash}).", "Confirmacao explicita validada."]
    if transport:
        stages.append(f"Request CTS informada: {transport}.")
    try:
        _lock_write_sources(
            object_uri, [(source_uri, code)], stages, transport,
            {source_uri: actual_hash},
        )
        return _activate_sources_and_verify(object_name, object_uri, [(source_uri, code)], stages)
    except Exception as exc:
        raise ro.AdtError(
            f"ERRO/PARCIAL ao atualizar {type_name} {object_name}; nao repita sem consultar o estado real. "
            f"Etapas: {' | '.join(stages)}. Detalhe: {exc}"
        ) from exc


def adt_request(method: str, path: str, body: str = "", content_type: str = "",
                accept: str = "application/xml", params_json: str = "{}",
                confirmation: str = "") -> str:
    """Executa uma chamada HTTP direta a um endpoint ADT do ambiente selecionado.

    Ferramenta de baixo nivel para recursos ADT sem adaptador tipado. So aceita
    GET/POST/PUT/DELETE dentro de /sap/bc/adt/*. Toda escrita exige allow_write=true
    e confirmation vinculada ao hash do destino e da chamada apos autorizacao do usuario.
    A ferramenta nao deduz payloads, locks, ativacao ou requests: siga o contrato ADT.

    Args:
        method: GET, POST, PUT ou DELETE.
        path: Caminho absoluto relativo ao host, obrigatoriamente em /sap/bc/adt/.
        body: Corpo texto para o endpoint, como fonte ABAP ou XML ADT.
        content_type: Media type exigido pelo endpoint para o corpo.
        accept: Media type esperado na resposta.
        params_json: Objeto JSON com query parameters, sem incluir sap-client ou sap-language.
        confirmation: Para escrita, CONFIRMAR ADT <METODO> <HASH_12> apos autorizacao explicita do usuario.
    """
    verb = (method or "").strip().upper()
    if verb not in {"GET", "POST", "PUT", "DELETE"}:
        raise ro.AdtError("method deve ser GET, POST, PUT ou DELETE.")
    request_path = (path or "").strip()
    if "?" in request_path or "#" in request_path or any(ord(ch) < 32 for ch in request_path):
        raise ro.AdtError("Informe o caminho ADT sem query string ou fragmento; use params_json para parametros.")
    ro._check_path(request_path)
    try:
        decoded_path = unquote(request_path, errors="strict")
    except UnicodeDecodeError as exc:
        raise ro.AdtError("O caminho ADT contem codificacao URL invalida.") from exc
    if ("%" in decoded_path or "\\" in decoded_path or "?" in decoded_path or "#" in decoded_path
            or "://" in decoded_path or any(part in {".", ".."} for part in decoded_path.split("/"))
            or not decoded_path.startswith("/sap/bc/adt/")):
        raise ro.AdtError("A chamada direta so pode acessar recursos /sap/bc/adt/*.")

    try:
        params = json.loads(params_json or "{}")
    except json.JSONDecodeError as exc:
        raise ro.AdtError(f"params_json deve conter um objeto JSON valido: {exc}") from exc
    if not isinstance(params, dict):
        raise ro.AdtError("params_json deve ser um objeto JSON com parametros ADT.")
    for key, value in params.items():
        if not isinstance(key, str) or not key or any(ord(ch) < 32 for ch in key):
            raise ro.AdtError("As chaves em params_json devem ser nomes de parametro validos.")
        values = value if isinstance(value, list) else [value]
        if any(not isinstance(item, (str, int, float, bool)) for item in values):
            raise ro.AdtError("Os valores de params_json devem ser texto, numero, booleano ou listas desses tipos.")

    payload = body or ""
    if not isinstance(payload, str) or len(payload) > 1_000_000:
        raise ro.AdtError("O corpo precisa ser texto e ter no maximo 1.000.000 caracteres.")
    media_types = (content_type or "", accept or "")
    if any("\r" in value or "\n" in value for value in media_types):
        raise ro.AdtError("Content-Type e Accept nao podem conter quebras de linha.")
    if verb == "GET" and payload:
        raise ro.AdtError("GET nao aceita corpo; envie os filtros em params_json.")

    if verb == "GET":
        c = ro.client()
        profile = ro.current_profile()
        response = c._send("GET", request_path, params, {"Accept": accept or "application/xml"})
        ro._raise_for(response)
        return (
            f"Ambiente: {profile['profile_id']} | {profile['url']} | mandante {profile.get('client') or 'default'}\n"
            f"GET {request_path}\nHTTP {response.status_code}\n"
            f"Content-Type: {response.headers.get('content-type', 'desconhecido')}\n"
            f"{_truncate(response.text or '')}"
        )

    _require_write_enabled()
    profile = ro.current_profile()
    confirmation_payload = {
        "environment": profile.get("profile_id"),
        "url": profile.get("url"),
        "client": profile.get("client"),
        "username": profile.get("username"),
        "method": verb,
        "path": request_path,
        "params": params,
        "content_type": content_type or "",
        "accept": accept or "application/xml",
        "body_sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
    }
    canonical_confirmation_payload = json.dumps(
        confirmation_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    request_fingerprint = hashlib.sha256(canonical_confirmation_payload.encode("utf-8")).hexdigest()
    expected_confirmation = f"CONFIRMAR ADT {verb} {request_fingerprint[:12]}"
    if (confirmation or "").strip().upper() != expected_confirmation.upper():
        raise ro.AdtError(
            "A chamada ADT mutavel exige confirmacao vinculada ao ambiente, metodo, caminho, parametros, "
            "media types e hash do corpo. Apresente esses dados ao usuario e aguarde autorizacao explicita; "
            f"para este plano, informe: {expected_confirmation}"
        )
    response = _write_request(
        verb, request_path, params=params, data=payload,
        content_type=content_type or None,
        accept=accept or "application/xml",
    )
    return (
        f"Ambiente: {profile['profile_id']} | {profile['url']} | mandante {profile.get('client') or 'default'}\n"
        f"{verb} {request_path}\n"
        f"Parametros: {json.dumps(params, ensure_ascii=False, sort_keys=True)}\n"
        f"SHA256 do corpo: {confirmation_payload['body_sha256']}\n"
        f"Fingerprint: {request_fingerprint}\nHTTP {response.status_code}\n"
        f"Content-Type: {response.headers.get('content-type', 'desconhecido')}\n"
        f"{_truncate(response.text or '')}"
    )


def complete_abap_program(name: str, source: str, package: str,
                           transport_request: str = "") -> str:
    """Completa report Z/Y se o fonte atual for esqueleto vazio.

    Esta ferramenta foi desenhada para recuperar reports cujo objeto foi criado, mas
    cuja gravacao falhou. Exige request para pacote transportavel e recusa fonte com logica.

    Args:
        package: Required package name; must match the package found for this report.
        transport_request: Existing CTS request number, required when the object is outside $TMP.
    """
    _require_write_enabled()
    object_name = (name or "").strip().upper()
    if not re.fullmatch(r"[ZY][A-Z0-9_]{1,29}", object_name):
        raise ro.AdtError("Nome invalido. Informe um report Z*/Y* de ate 30 caracteres.")
    code = _validate_report_source(object_name, source)
    metadata = _program_metadata(object_name)
    if not metadata:
        raise ro.AdtError(f"O programa {object_name} nao foi encontrado; use create_abap_program para um objeto novo.")
    package = _confirm_object_package(metadata, package, object_name)
    transport = _transport_for_package(package, transport_request)
    object_uri = metadata.get("uri") or f"/sap/bc/adt/programs/programs/{object_name.lower()}"
    current = ro.client().get(f"{object_uri}/source/main", accept="text/plain")

    # Guardrail: aceita somente shell gerado pelo ADT: comentario(s), linha REPORT e vazios.
    residual = []
    report_line_found = False
    for line in current.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        trimmed = line.strip()
        if not trimmed or trimmed.startswith("*") or trimmed.startswith('"'):
            continue
        if re.fullmatch(rf"REPORT\s+{re.escape(object_name)}\s*\.", trimmed, re.IGNORECASE):
            report_line_found = True
            continue
        residual.append(trimmed)
    if not report_line_found or residual:
        raise ro.AdtError(
            f"O fonte atual de {object_name} nao e um esqueleto vazio seguro. Nenhuma alteracao foi feita."
        )

    current_hash = _source_sha256(current)
    stages = [f"Fonte anterior validado como esqueleto vazio em {package}."]
    if transport:
        stages.append(f"Request CTS informada: {transport}.")
    try:
        _lock_write_unlock(object_uri, code, stages, transport, current_hash)
        return _activate_and_verify(object_name, object_uri, code, stages)
    except Exception as e:
        raise ro.AdtError(
            f"ERRO/PARCIAL ao completar {object_name}; nao repita sem consultar o estado real.\n"
            f"Etapas: {' | '.join(stages)}\nDetalhe: {e}"
        ) from e


# -------------------- Politica de escrita --------------------
# Os adaptadores tipados restringem os nomes a Z/Y. A chamada ADT de baixo nivel
# permanece no host ADT selecionado e exige perfil habilitado e confirmacao exata.

def _require_write_enabled() -> None:
    profile = ro.current_profile()
    if not profile.get("allow_write", False):
        raise ro.AdtError(
            f"Escrita desabilitada para o ambiente {profile['profile_id']}. "
            "Habilite-a somente ao cadastrar um ambiente DEV autorizado."
        )

def _assert_custom_report(name: str) -> str:
    obj = (name or "").strip().upper()
    if not re.fullmatch(r"[ZY][A-Z0-9_]{1,29}", obj):
        raise ro.AdtError("Politica de seguranca: somente reports Z*/Y* com ate 30 caracteres sao permitidos.")
    return obj

def _source_sha256(source: str) -> str:
    return hashlib.sha256(_normalized_source(source).encode("utf-8")).hexdigest()

def inspect_abap_program_for_edit(name: str) -> str:
    """Inspeciona report Z/Y em qualquer pacote e retorna hash para controle de alteracao.
    Para objetos transportáveis, informe a request CTS no update_abap_program.
    Confirme no update_abap_program o mesmo package devolvido aqui.
    """
    _require_write_enabled()
    object_name = _assert_custom_report(name)
    metadata = _program_metadata(object_name)
    if not metadata:
        raise ro.AdtError(f"Report {object_name} nao encontrado.")
    object_uri = metadata.get("uri") or f"/sap/bc/adt/programs/programs/{object_name.lower()}"
    current = ro.client().get(f"{object_uri}/source/main", accept="text/plain")
    digest = _source_sha256(current)
    return (
        f"INSPECAO: {object_name}\n"
        f"Pacote: {metadata.get('package') or 'desconhecido'}\n"
        f"URI: {object_uri}\n"
        f"SHA256 do fonte atual: {digest}\n"
        "Nenhuma alteracao foi feita. Para editar, informe este hash como expected_current_sha256 "
        "e forneca confirmacao vinculada ao fonte novo no formato "
        "'CONFIRMAR ALTERACAO <NOME> <SHA256_NOVO_12_CARACTERES>'. "
        + ("Na atualizacao, informe transport_request para pacote transportavel." if (metadata.get('package') or '').upper() not in {'$TMP', 'TMP'} else "")
    )

def update_abap_program(name: str, source: str, expected_current_sha256: str,
                        confirmation: str, package: str, transport_request: str = "") -> str:
    """Atualiza report Z/Y em qualquer pacote com hash, confirmacao e request CTS quando necessaria.
    Args:
        package: Required package name; must match the package found for this report.
        transport_request: Existing CTS request number, required when the object is outside $TMP.
    """
    _require_write_enabled()
    object_name = _assert_custom_report(name)
    code = _validate_report_source(object_name, source)
    metadata = _program_metadata(object_name)
    if not metadata:
        raise ro.AdtError(f"Report {object_name} nao encontrado; use create_abap_program para criar um novo.")
    current_package = _confirm_object_package(metadata, package, object_name)
    transport = _transport_for_package(current_package, transport_request)
    object_uri = metadata.get("uri") or f"/sap/bc/adt/programs/programs/{object_name.lower()}"
    current = ro.client().get(f"{object_uri}/source/main", accept="text/plain")
    actual_hash = _source_sha256(current)
    if not expected_current_sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_current_sha256.strip()):
        raise ro.AdtError("Informe expected_current_sha256 com o hash SHA256 retornado pela inspecao.")
    if actual_hash.lower() != expected_current_sha256.strip().lower():
        raise ro.AdtError("O fonte mudou desde a inspecao. Nenhuma alteracao feita; inspecione novamente.")
    new_hash = _source_sha256(code)
    expected_confirmation = f"CONFIRMAR ALTERACAO {object_name} {new_hash[:12]}"
    if (confirmation or "").strip().upper() != expected_confirmation.upper():
        raise ro.AdtError(
            "Confirmacao ausente ou nao corresponde ao conteudo proposto. "
            f"Para autorizar exatamente este fonte, informe: {expected_confirmation}"
        )
    if actual_hash == new_hash:
        return f"NENHUMA ALTERACAO: o fonte de {object_name} ja corresponde ao conteudo proposto."
    stages = [f"Fonte anterior conferido por SHA256 ({actual_hash}).", "Confirmacao explicita validada."]
    if transport:
        stages.append(f"Request CTS informada: {transport}.")
    try:
        _lock_write_unlock(object_uri, code, stages, transport, actual_hash)
        return _activate_and_verify(object_name, object_uri, code, stages)
    except Exception as e:
        raise ro.AdtError(
            f"ERRO/PARCIAL ao atualizar {object_name}; nao repita sem consultar o estado real. "
            f"Etapas: {' | '.join(stages)}. Detalhe: {e}"
        ) from e

def _serve() -> None:
    try:
        from mcp.server.mcpserver import MCPServer as _Server
    except ImportError:
        from mcp.server.fastmcp import FastMCP as _Server
    try:
        from mcp.types import ToolAnnotations
        read_annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
        write_annotations = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)
        inspection_annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
    except Exception:
        read_annotations = None
        write_annotations = None
        inspection_annotations = None

    server = _Server("sap-adt-mcp-write")
    for fn in (ro.list_environments, ro.test_connection, ro.get_adt_discovery, ro.search_objects,
               ro.get_source, ro.get_source_by_uri, ro.list_package,
               ro.list_object_capabilities):
        safe_fn = ro._safe(fn)
        server.tool(annotations=read_annotations)(safe_fn) if read_annotations else server.tool()(safe_fn)

    save_tool = ro._safe(ro.save_environment)
    if write_annotations:
        local_write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
        server.tool(annotations=local_write)(save_tool)
    else:
        server.tool()(save_tool)

    create_tool = ro.environment_tool(create_abap_program)
    complete_tool = ro.environment_tool(complete_abap_program)
    inspect_tool = ro.environment_tool(inspect_abap_program_for_edit)
    update_tool = ro.environment_tool(update_abap_program)
    create_class_tool = ro.environment_tool(create_abap_class)
    create_interface_tool = ro.environment_tool(create_abap_interface)
    inspect_object_tool = ro.environment_tool(inspect_abap_object_for_edit)
    update_object_tool = ro.environment_tool(update_abap_object)
    raw_request_tool = ro.environment_tool(adt_request)
    if write_annotations:
        raw_annotations = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)
    else:
        raw_annotations = None
    if write_annotations:
        server.tool(annotations=write_annotations)(create_tool)
        server.tool(annotations=write_annotations)(complete_tool)
        server.tool(annotations=write_annotations)(inspect_tool)
        server.tool(annotations=write_annotations)(update_tool)
        server.tool(annotations=write_annotations)(create_class_tool)
        server.tool(annotations=write_annotations)(create_interface_tool)
        server.tool(annotations=inspection_annotations)(inspect_object_tool)
        server.tool(annotations=write_annotations)(update_object_tool)
        server.tool(annotations=raw_annotations)(raw_request_tool)
    else:
        server.tool()(create_tool)
        server.tool()(complete_tool)
        server.tool()(inspect_tool)
        server.tool()(update_tool)
        server.tool()(create_class_tool)
        server.tool()(create_interface_tool)
        server.tool()(inspect_object_tool)
        server.tool()(update_object_tool)
        server.tool()(raw_request_tool)
    server.run()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MCP SAP ADT com leitura, adaptadores ABAP e chamada direta ADT"
    )
    parser.add_argument("--set-password", action="store_true", help="grava senha no keyring")
    parser.add_argument("--test", action="store_true", help="testa conexÃ£o SAP e encerra")
    parser.add_argument("--environment", help="alias do perfil SAP local")
    args = parser.parse_args()
    try:
        if args.set_password:
            ro._set_password(args.environment)
        elif args.test:
            message = ro._safe(ro.test_connection)(args.environment)
            print(message)
            sys.exit(1 if message.startswith("ERRO") else 0)
        else:
            _serve()
    except ro.AdtError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
