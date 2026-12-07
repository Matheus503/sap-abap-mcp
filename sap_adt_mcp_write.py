#!/usr/bin/env python3
"""
sap_adt_mcp_write.py - MCP SAP ADT com escrita controlada de reports Z/Y.

Esta Ã© uma extensÃ£o separada do servidor somente-leitura sap_adt_mcp.py.
MantÃ©m o servidor somente-leitura separado e adiciona ferramentas controladas:
  - cria um NOVO report Z*/Y* no pacote informado;
  - recusa nomes que jÃ¡ existam;
  - grava fonte usando lockHandle;
  - libera o lock e solicita ativaÃ§Ã£o;
  - ediÃ§Ã£o de report existente exige hash atual + confirmaÃ§Ã£o vinculada ao novo fonte;
  - usa uma request existente informada para objetos em pacotes transportaveis,
  - NÃƒO cria/solta requests de transporte,
    NÃƒO exclui objetos e NÃƒO suporta escrita genÃ©rica em outros tipos.

A gravaÃ§Ã£o Ã© desabilitada por padrÃ£o. Para habilitar a ferramenta de escrita,
habilite `allow_write` somente no perfil local de um ambiente DEV autorizado.
"""
from __future__ import annotations

import argparse
import html
import os
import re
import sys
from urllib.parse import quote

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


def _lock_write_unlock(object_uri: str, code: str, stages: list[str],
                       transport_request: str = "") -> None:
    """Bloqueia, grava e libera o report. Usado por criacao e recuperacao controlada."""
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

    source_saved = False
    unlock_error: str | None = None
    try:
        _write_request(
            "PUT", f"{object_uri}/source/main",
            params={"lockHandle": lock_handle,
                    **({"corrNr": transport_request} if transport_request else {})},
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
        except Exception as e:
            unlock_error = str(e)
            stages.append("ATENCAO: nao foi possivel confirmar a liberacao do lock.")
    if not source_saved:
        suffix = f" Detalhe do unlock: {unlock_error}" if unlock_error else ""
        raise ro.AdtError("; ".join(stages) + suffix)
    if unlock_error:
        raise ro.AdtError("; ".join(stages) + f" Detalhe: {unlock_error}. Confira o lock antes de prosseguir.")


def _activate_and_verify(object_name: str, object_uri: str, code: str, stages: list[str]) -> str:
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

    try:
        active_source = ro.client().get(
            f"{object_uri}/source/main",
            accept="text/plain",
            params={"version": "active"},
        )
    except Exception as verify_error:
        raise ro.AdtError(
            "O fonte foi enviado, mas nao foi possivel verificar a versao ativa. "
            f"Ativacao: {activation_detail}. Verificacao: {verify_error}. "
            "Consulte o objeto no ADT/SE38 antes de tentar novamente."
        ) from verify_error

    if _normalized_source(active_source) != _normalized_source(code):
        raise ro.AdtError(
            "O SAP nao retornou na versao ativa o mesmo fonte enviado. "
            f"Ativacao: {activation_detail}. O fonte pode estar salvo, mas inativo/diferente; confira no ADT/SE38."
        )
    stages.append("Verificacao confirmada: o fonte ativo corresponde ao enviado.")
    return (
        f"SUCESSO: {object_name}; fonte gravado e confirmado na versao ativa.\n"
        f"URI: {object_uri}\nEtapas: " + " | ".join(stages)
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

    stages = [f"Fonte anterior validado como esqueleto vazio em {package}."]
    if transport:
        stages.append(f"Request CTS informada: {transport}.")
    try:
        _lock_write_unlock(object_uri, code, stages, transport)
        return _activate_and_verify(object_name, object_uri, code, stages)
    except Exception as e:
        raise ro.AdtError(
            f"ERRO/PARCIAL ao completar {object_name}; nao repita sem consultar o estado real.\n"
            f"Etapas: {' | '.join(stages)}\nDetalhe: {e}"
        ) from e


# -------------------- Politica de seguranca integrada --------------------
# Este servidor nao implementa escrita generica em tabelas nem alteracoes DDIC.
# Todas as operacoes de escrita sao limitadas a reports Z/Y; pacotes transportaveis
# exigem request CTS informada. Tabelas e DDIC permanecem bloqueados.
import hashlib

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
        _lock_write_unlock(object_uri, code, stages, transport)
        return _activate_and_verify(object_name, object_uri, code, stages)
    except Exception as e:
        raise ro.AdtError(
            f"ERRO/PARCIAL ao atualizar {object_name}; nao repita sem consultar o estado real. "
            f"Etapas: {' | '.join(stages)}. Detalhe: {e}"
        ) from e

def blocked_table_write(*args, **kwargs) -> str:
    """Bloqueia escrita direta em tabelas; nao existe API de mutacao de dados neste servidor."""
    raise ro.AdtError(
        "Operacao bloqueada pela politica MCP: escrita direta em tabelas SAP nao e suportada. "
        "Mudancas de dados Z/Y exigem fluxo de negocio aprovado e confirmacao explicita; "
        "tabelas standard nunca podem ser alteradas por este MCP."
    )

def blocked_ddic_change(*args, **kwargs) -> str:
    """Bloqueia alteracoes de dicionario/DDIC neste servidor."""
    raise ro.AdtError(
        "Operacao bloqueada pela politica MCP: alteracoes DDIC, tabelas, estruturas, dominios "
        "e elementos de dados nao sao suportadas por este servidor."
    )


def _serve() -> None:
    try:
        from mcp.server.mcpserver import MCPServer as _Server
    except ImportError:
        from mcp.server.fastmcp import FastMCP as _Server
    try:
        from mcp.types import ToolAnnotations
        read_annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
        write_annotations = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
    except Exception:
        read_annotations = None
        write_annotations = None

    server = _Server("sap-adt-mcp-write")
    for fn in (ro.list_environments, ro.test_connection, ro.search_objects,
               ro.get_source, ro.get_source_by_uri, ro.list_package):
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
    if write_annotations:
        server.tool(annotations=write_annotations)(create_tool)
        server.tool(annotations=write_annotations)(complete_tool)
        server.tool(annotations=write_annotations)(inspect_tool)
        server.tool(annotations=write_annotations)(update_tool)
        server.tool(annotations=write_annotations)(blocked_table_write)
        server.tool(annotations=write_annotations)(blocked_ddic_change)
    else:
        server.tool()(create_tool)
        server.tool()(complete_tool)
        server.tool()(inspect_tool)
        server.tool()(update_tool)
        server.tool()(blocked_table_write)
        server.tool()(blocked_ddic_change)
    server.run()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MCP SAP ADT com leitura e escrita controlada de reports ABAP Z/Y"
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
