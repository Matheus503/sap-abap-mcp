#!/usr/bin/env python3
"""
sap_adt_mcp.py - MCP server SOMENTE LEITURA para SAP ABAP via ADT REST API.

Roda na SUA maquina (stdio), conversa com o servidor SAP via HTTPS em /sap/bc/adt/*
(a mesma API usada pelo ADT no Eclipse/VS Code) e expoe ferramentas para hosts MCP:

  - test_connection     : valida URL, mandante, usuario e senha
  - search_objects      : busca no repositorio (quickSearch), com filtro por tipo
  - get_source          : le o fonte de PROG, INCL, CLAS, INTF, FUNC, DDLS, DDLX, DCLS, BDEF, TABL, STRU
  - get_source_by_uri   : le o fonte a partir da URI ADT retornada pela busca
  - list_package        : lista objetos de um pacote

Seguranca (by design):
  - Nenhuma operacao de escrita: sem lock, sem set source, sem ativacao, sem transporte.
  - GET apenas em /sap/bc/adt/*; o unico POST permitido e o de leitura de arvore de pacote.
  - Sem data preview (nao le conteudo de tabelas de negocio).
  - Senha lida do cofre do sistema operacional (keyring) ou da variavel SAP_PASSWORD.
    Nunca e registrada em log nem devolvida nas respostas.
  - Trava anti-bloqueio: apos o primeiro HTTP 401 o servidor nao envia mais nenhuma
    requisicao ao SAP ate ser reiniciado (no maximo 1 tentativa invalida por processo).

Uso:
  python sap_adt_mcp.py --set-password   # grava a senha no cofre do SO (pede via getpass)
  python sap_adt_mcp.py --test           # testa a conexao no terminal
  python sap_adt_mcp.py                  # sobe o MCP server (stdio) - modo usado pelos hosts MCP
"""
from __future__ import annotations

import argparse
import contextvars
import getpass
import inspect
import os
import sys
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
import xml.etree.ElementTree as ET
from urllib.parse import quote

import requests
import sap_adt_profiles as profiles
from sap_adt_capabilities import list_object_capabilities

KEYRING_SERVICE = "sap-adt-mcp"
NS_ADTCORE = "http://www.sap.com/adt/core"
MAX_CHARS = int(os.getenv("SAP_MAX_CHARS", "200000"))
TIMEOUT = int(os.getenv("SAP_TIMEOUT", "60"))

# Caminhos ADT de fonte por tipo de objeto ({n} = nome em minusculas, URL-encoded)
SOURCE_PATHS = {
    "PROG": "/sap/bc/adt/programs/programs/{n}/source/main",
    "INCL": "/sap/bc/adt/programs/includes/{n}/source/main",
    "CLAS": "/sap/bc/adt/oo/classes/{n}/source/main",
    "INTF": "/sap/bc/adt/oo/interfaces/{n}/source/main",
    "DDLS": "/sap/bc/adt/ddic/ddl/sources/{n}/source/main",       # CDS view / view entity
    "DDLX": "/sap/bc/adt/ddic/ddlx/sources/{n}/source/main",      # metadata extension
    "DCLS": "/sap/bc/adt/acm/dcl/sources/{n}/source/main",        # access control
    "BDEF": "/sap/bc/adt/bo/behaviordefinitions/{n}/source/main", # RAP behavior definition
    "TABL": "/sap/bc/adt/ddic/tables/{n}/source/main",            # tabela transparente
    "STRU": "/sap/bc/adt/ddic/structures/{n}/source/main",        # estrutura
}
CLASS_INCLUDES = {"definitions", "implementations", "macros", "testclasses"}

# POSTs permitidos (somente leitura). Qualquer outro POST e bloqueado.
READONLY_POST = {"/sap/bc/adt/repository/nodestructure"}


class AdtError(RuntimeError):
    pass


# Trava anti-bloqueio: apos o primeiro HTTP 401 nenhuma nova requisicao e enviada
# ao SAP ate o processo ser reiniciado (Quit + reabrir o host MCP).
AUTH_LOCK_MSG = ("Senha desatualizada, rode --set-password e reinicie o host MCP. "
                 "Nenhuma nova tentativa de login sera feita ate o reinicio, para nao "
                 "bloquear o usuario no SAP. (Causa tambem possivel: usuario/mandante "
                 "incorretos ou usuario ja bloqueado - confira na SU01.)")
_ACTIVE_ENVIRONMENT: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "sap_adt_active_environment", default=None
)


def _enc(name: str) -> str:
    # Namespaces (/ABC/ZOBJ) precisam ser codificados por inteiro
    return quote(name.strip().lower(), safe="")


def _check_path(path: str) -> None:
    if not path.startswith("/sap/bc/adt/") or ".." in path or "://" in path:
        raise AdtError(f"Caminho fora do escopo ADT permitido: {path}")


def _raise_for(r: requests.Response) -> None:
    if r.ok:
        return
    hint = {
        401: "Autenticacao falhou (usuario/senha/mandante ou usuario bloqueado).",
        403: "Sem autorizacao para este recurso - verifique SU53/STAUTHTRACE no SAP.",
        404: "Objeto ou servico nao encontrado (nome/tipo incorretos ou servico ICF inativo).",
    }.get(r.status_code, "Erro HTTP retornado pelo servidor SAP.")
    body = (r.text or "")[:800]
    raise AdtError(f"HTTP {r.status_code}: {hint}\n{body}")


class AdtClient:
    def __init__(self, profile: dict) -> None:
        self.profile = profile
        self.profile_id = profile["profile_id"]
        self.base = profile["url"].rstrip("/")
        user = profile["username"]
        self.sap_client = profile.get("client") or None
        self.language = profile.get("language", "PT")
        pwd = profiles.get_password(profile)
        if not pwd:
            raise AdtError(
                f"Senha não cadastrada para {self.profile_id}. Rode "
                f"'{sys.executable} {Path(__file__).with_name('sap_adt_mcp_setup.py')} "
                f"set-password --environment {self.profile_id}' no terminal local."
            )
        self.s = requests.Session()
        self.s.auth = (user, pwd)
        ca_bundle = profile.get("ca_bundle") or ""
        if ca_bundle:
            self.s.verify = ca_bundle
        else:
            self.s.verify = bool(profile.get("verify_ssl", True))
        self.s.headers["User-Agent"] = "sap-adt-mcp-readonly/1.0"
        self._csrf: str | None = None
        self._auth_failed = False

    def _params(self, extra: dict | None = None) -> dict:
        p = dict(extra or {})
        if self.sap_client:
            p["sap-client"] = self.sap_client
        p["sap-language"] = self.language
        return p

    def _send(self, method: str, path: str, params: dict | None,
              headers: dict) -> requests.Response:
        """Unico ponto de saida HTTP: aplica a trava anti-bloqueio."""
        if self._auth_failed:
            raise AdtError(AUTH_LOCK_MSG)
        r = self.s.request(method, self.base + path, params=self._params(params),
                           headers=headers, timeout=TIMEOUT)
        if r.status_code == 401:
            self._auth_failed = True
            raise AdtError(f"HTTP 401: autenticacao recusada pelo SAP. {AUTH_LOCK_MSG}")
        return r

    def get(self, path: str, accept: str = "text/plain", params: dict | None = None) -> str:
        _check_path(path)
        r = self._send("GET", path, params, {"Accept": accept})
        _raise_for(r)
        return r.text

    def _fetch_csrf(self) -> None:
        r = self._send("GET", "/sap/bc/adt/discovery", None,
                       {"x-csrf-token": "fetch", "Accept": "application/atomsvc+xml"})
        _raise_for(r)
        self._csrf = r.headers.get("x-csrf-token")

    def post_readonly(self, path: str, params: dict, accept: str) -> str:
        _check_path(path)
        if path not in READONLY_POST:
            raise AdtError(f"POST bloqueado (servidor somente leitura): {path}")
        if not self._csrf:
            self._fetch_csrf()
        for attempt in (1, 2):
            r = self._send("POST", path, params,
                           {"x-csrf-token": self._csrf or "", "Accept": accept})
            if (r.status_code == 403 and attempt == 1
                    and r.headers.get("x-csrf-token", "").lower() == "required"):
                self._fetch_csrf()
                continue
            _raise_for(r)
            return r.text
        raise AdtError("Falha ao renovar CSRF token.")


def _truncate(text: str) -> str:
    if len(text) <= MAX_CHARS:
        return text
    return text[:MAX_CHARS] + f"\n\n*** TRUNCADO em {MAX_CHARS} caracteres (total {len(text)}) ***"


# --------------------------------------------------------------------------- tools
_clients: dict[tuple, AdtClient] = {}


@contextmanager
def environment_scope(environment: str | None = None):
    token = _ACTIVE_ENVIRONMENT.set(environment or _ACTIVE_ENVIRONMENT.get())
    try:
        yield
    finally:
        _ACTIVE_ENVIRONMENT.reset(token)


def environment_tool(fn):
    """Expose `environment` on a tool and scope all helper calls to that profile."""
    signature = inspect.signature(fn)
    if "environment" in signature.parameters:
        return fn
    parameters = list(signature.parameters.values())
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters):
        raise TypeError(f"Não é possível anexar ambiente à ferramenta {fn.__name__}.")
    parameters.append(inspect.Parameter(
        "environment", kind=inspect.Parameter.KEYWORD_ONLY,
        default=None, annotation=str | None,
    ))

    @wraps(fn)
    def wrapped(*args, environment: str | None = None, **kwargs):
        with environment_scope(environment):
            return fn(*args, **kwargs)

    wrapped.__signature__ = signature.replace(parameters=parameters)
    wrapped.__annotations__ = dict(getattr(fn, "__annotations__", {}))
    wrapped.__annotations__["environment"] = str | None
    return wrapped


def current_profile() -> dict:
    try:
        return profiles.resolve_profile(_ACTIVE_ENVIRONMENT.get())
    except profiles.ProfileError as exc:
        raise AdtError(str(exc)) from exc


def client(environment: str | None = None) -> AdtClient:
    try:
        profile = profiles.resolve_profile(environment or _ACTIVE_ENVIRONMENT.get())
    except profiles.ProfileError as exc:
        raise AdtError(str(exc)) from exc
    key = (profile["profile_id"], profile["url"], profile.get("client"),
           profile["username"], profile.get("language"), profile.get("ca_bundle"),
           profile.get("verify_ssl"), profile.get("allow_write"))
    if key not in _clients:
        _clients[key] = AdtClient(profile)
    return _clients[key]


def list_environments() -> str:
    """Lista os perfis locais disponíveis para esta pessoa e esta máquina."""
    rows = profiles.available_profiles()
    if not rows:
        return (
            "Nenhum ambiente cadastrado. Use save_environment com o alias, URL, mandante "
            "e usuário SAP; depois grave a senha no cofre local com sap_adt_mcp_setup.py."
        )
    return "\n".join(
        f"{item['profile_id']}: {item['url']} | mandante {item.get('client') or 'não definido'} | "
        f"usuário {profiles.masked_user(item.get('username', ''))} | "
        f"escrita {'habilitada' if item.get('allow_write') else 'desabilitada'}"
        for item in rows
    )


def save_environment(environment: str, url: str, sap_client: str, sap_user: str,
                     language: str = "PT", ca_bundle: str = "",
                     verify_ssl: bool = True, allow_write: bool = False) -> str:
    """Cadastra/atualiza metadados locais de um ambiente. Não recebe nem salva a senha."""
    profile = profiles.save_profile(
        environment, url=url, client=sap_client, username=sap_user, language=language,
        ca_bundle=ca_bundle, verify_ssl=verify_ssl, allow_write=allow_write,
    )
    script = Path(__file__).with_name("sap_adt_mcp_setup.py")
    command = f'"{sys.executable}" "{script}" set-password --environment {profile["profile_id"]}'
    return (
        f"Ambiente {profile['profile_id']} cadastrado localmente. Senha não foi solicitada nem armazenada.\n"
        f"No terminal local, execute: {command}\n"
        "Depois reinicie o cliente MCP e chame test_connection com environment igual ao alias cadastrado."
    )


def test_connection(environment: str | None = None) -> str:
    """Valida conectividade, mandante e credenciais chamando /sap/bc/adt/discovery."""
    c = client(environment)
    c.get("/sap/bc/adt/discovery", accept="application/atomsvc+xml")
    return f"OK: [{c.profile_id}] conectado em {c.base} (mandante {c.sap_client or 'default'})."


def get_adt_discovery(environment: str | None = None) -> str:
    """Retorna o catalogo de servicos ADT publicado pelo ambiente selecionado."""
    xml = client(environment).get("/sap/bc/adt/discovery", accept="application/atomsvc+xml")
    return _truncate(xml)


def search_objects(query: str, object_type: str | None = None, max_results: int = 50,
                   environment: str | None = None) -> str:
    """Busca objetos no repositorio ABAP. 'query' aceita curinga (ex.: ZCL_SD*).
    'object_type' opcional no formato ADT (ex.: CLAS, PROG, DDLS, FUGR, INTF, TABL).
    Retorna tipo, nome, pacote, descricao e URI ADT (use a URI em get_source_by_uri)."""
    params = {"operation": "quickSearch", "query": query, "maxResults": str(min(max_results, 200))}
    if object_type:
        params["objectType"] = object_type
    xml = client(environment).get("/sap/bc/adt/repository/informationsystem/search",
                       accept="application/xml", params=params)
    root = ET.fromstring(xml)
    rows = []
    for ref in root.iter(f"{{{NS_ADTCORE}}}objectReference"):
        a = lambda k: ref.get(f"{{{NS_ADTCORE}}}{k}", "")
        rows.append(f"{a('type'):<10} {a('name'):<40} pkg={a('packageName'):<20} "
                    f"{a('description')}\n           uri={a('uri')}")
    return "\n".join(rows) if rows else "Nenhum objeto encontrado."


def get_source(object_type: str, name: str, include: str | None = None,
               function_group: str | None = None,
               environment: str | None = None) -> str:
    """Le o fonte de um objeto.
    object_type: PROG, INCL, CLAS, INTF, FUNC, DDLS, DDLX, DCLS, BDEF, TABL, STRU.
    include (apenas CLAS): definitions | implementations | macros | testclasses.
    function_group: obrigatorio para FUNC (modulo de funcao)."""
    t = object_type.upper().split("/")[0]
    if t == "FUNC":
        if not function_group:
            raise AdtError("Para FUNC informe function_group (descubra via search_objects).")
        path = (f"/sap/bc/adt/functions/groups/{_enc(function_group)}"
                f"/fmodules/{_enc(name)}/source/main")
    elif t == "CLAS" and include:
        inc = include.lower()
        if inc not in CLASS_INCLUDES:
            raise AdtError(f"Include invalido. Use um de: {sorted(CLASS_INCLUDES)}")
        path = f"/sap/bc/adt/oo/classes/{_enc(name)}/includes/{inc}"
    elif t in SOURCE_PATHS:
        path = SOURCE_PATHS[t].format(n=_enc(name))
    else:
        raise AdtError(f"Tipo nao suportado: {object_type}. Suportados: "
                       f"{sorted(list(SOURCE_PATHS) + ['FUNC'])}")
    return _truncate(client(environment).get(path))


def get_source_by_uri(uri: str, environment: str | None = None) -> str:
    """Le o fonte a partir de uma URI ADT retornada por search_objects/list_package
    (ex.: /sap/bc/adt/oo/classes/zcl_x). Acrescenta /source/main quando necessario."""
    path = uri.split("#")[0].split("?")[0]
    if "/source/" not in path and "/includes/" not in path:
        path = path.rstrip("/") + "/source/main"
    return _truncate(client(environment).get(path))


def list_package(package: str, environment: str | None = None) -> str:
    """Lista objetos (e subpacotes) de um pacote ABAP via arvore do repositorio."""
    xml = client(environment).post_readonly(
        "/sap/bc/adt/repository/nodestructure",
        params={"parent_type": "DEVC/K", "parent_name": package.upper(),
                "withShortDescriptions": "true"},
        accept="application/vnd.sap.as+xml",
    )
    root = ET.fromstring(xml)
    rows = []
    for node in root.iter():
        if node.tag.split("}")[-1] != "SEU_ADT_REPOSITORY_OBJ_NODE":
            continue
        f = {child.tag.split("}")[-1]: (child.text or "") for child in node}
        if not f.get("OBJECT_NAME"):
            continue
        rows.append(f"{f.get('OBJECT_TYPE',''):<10} {f.get('OBJECT_NAME',''):<40} "
                    f"{f.get('DESCRIPTION','')}\n           uri={f.get('OBJECT_URI','')}")
    return "\n".join(rows) if rows else "Pacote vazio ou nao encontrado."


# --------------------------------------------------------------------------- main
def _safe(fn):
    """Devolve erros como texto legivel ao cliente MCP (sem stack trace, sem credenciais)."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except AdtError as e:
            return f"ERRO: {e}"
        except profiles.ProfileError as e:
            return f"ERRO: {e}"
        except requests.exceptions.SSLError:
            return ("ERRO: falha de certificado TLS. Cadastre o arquivo CA corporativo (.pem) "
                    "no perfil com save_environment ou sap_adt_mcp_setup.py configure.")
        except requests.exceptions.ConnectionError:
            try:
                bound = inspect.signature(fn).bind_partial(*args, **kwargs).arguments
                target = bound.get("environment") or _ACTIVE_ENVIRONMENT.get()
                base = profiles.resolve_profile(target).get("url", "")
            except (AdtError, profiles.ProfileError, TypeError, ValueError):
                base = os.getenv("SAP_URL", "ambiente selecionado")
            return (f"ERRO: servidor SAP inacessivel ({base}). "
                    "Verifique VPN, host, porta HTTPS do ICM e firewall.")
        except requests.exceptions.Timeout:
            return f"ERRO: timeout apos {TIMEOUT}s (ajuste SAP_TIMEOUT)."
        except ET.ParseError as e:
            return f"ERRO: resposta XML inesperada do SAP ({e})."
    return wrapper


def _set_password(environment: str | None = None) -> None:
    profile = profiles.resolve_profile(environment)
    pwd = getpass.getpass(
        f"Senha SAP para {profile['profile_id']} / {profile['username']} (não será exibida): "
    )
    if not pwd:
        raise AdtError("Senha vazia; nenhuma credencial foi salva.")
    profiles.set_password(profile, pwd)
    print(f"Senha gravada no cofre do sistema para o ambiente {profile['profile_id']}.")


def _serve() -> None:
    # Compativel com SDK MCP 2.x (MCPServer) e 1.x (FastMCP)
    try:
        from mcp.server.mcpserver import MCPServer as _Server
    except ImportError:
        from mcp.server.fastmcp import FastMCP as _Server
    try:
        from mcp.types import ToolAnnotations
        ro = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
    except Exception:
        ro = None
    mcp = _Server("sap-adt-readonly")
    for fn in (list_environments, test_connection, get_adt_discovery, search_objects, get_source,
               get_source_by_uri, list_package, list_object_capabilities):
        fn = _safe(fn)
        mcp.tool(annotations=ro)(fn) if ro else mcp.tool()(fn)
    if ro:
        local_write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)
        mcp.tool(annotations=local_write)(_safe(save_environment))
    else:
        mcp.tool()(_safe(save_environment))
    mcp.run()  # stdio


def main() -> None:
    ap = argparse.ArgumentParser(description="MCP server somente leitura para SAP ADT")
    ap.add_argument("--set-password", action="store_true", help="grava a senha no keyring do SO")
    ap.add_argument("--test", action="store_true", help="testa a conexao e sai")
    ap.add_argument("--environment", help="alias do perfil SAP local")
    args = ap.parse_args()
    try:
        if args.set_password:
            _set_password(args.environment)
        elif args.test:
            msg = _safe(test_connection)(args.environment)
            print(msg)
            sys.exit(1 if msg.startswith("ERRO") else 0)
        else:
            _serve()
    except AdtError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
