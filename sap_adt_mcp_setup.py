#!/usr/bin/env python3
"""Interactive local setup for the SAP ADT MCP starter."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import tomlkit

import sap_adt_profiles as profiles

SERVER_NAME = "sap-abap-mcp"
ROOT = Path(__file__).resolve().parent
SERVER_SCRIPT = ROOT / "sap_adt_mcp_write.py"
DOCS_SERVER_URL = "https://mcp-abap.marianzeis.de/mcp"
MIN_NODE_VERSION = (24, 11, 1)

# These complementary servers cover UI5/Fiori/CAP/MDK projects and documentation.
# Their names stay CLI-safe because Claude Code rejects names containing `/` or `@`.
NPM_MCP_SERVERS = (
    ("ui5-mcp-server", "@ui5/mcp-server@0.3.3", ()),
    ("fiori-mcp", "@sap-ux/fiori-mcp-server@1.18.1", ("fiori-mcp",)),
    ("cds-mcp", "@cap-js/mcp-server@0.1.0", ()),
    ("ui5-webcomponents-mcp", "@ui5/webcomponents-mcp-server@0.1.2", ()),
    ("mdk-mcp", "@sap/mdk-mcp-server@0.4.4", ("--schema-version", "26.9")),
)


def _yes(prompt: str, default: bool = False) -> bool:
    suffix = " [S/n] " if default else " [s/N] "
    answer = input(prompt + suffix).strip().lower()
    return default if not answer else answer in {"s", "sim", "y", "yes"}


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(prompt + suffix + ": ").strip()
    return value or default


def configure_environment() -> None:
    print("Cadastro local do ambiente SAP. A senha ficará visível no terminal e pode ser colada.")
    profile_id = _ask("Alias do ambiente (ex.: S4HANA_DEV; sem espaços)").upper()
    url = _ask("URL base SAP (inclua https:// ou http://; sem /sap/...)")
    sap_client = _ask("Mandante SAP (3 dígitos)")
    sap_user = _ask("Usuário SAP")
    language = _ask("Idioma SAP", "PT").upper()
    ca_bundle = _ask("Arquivo CA corporativa .pem (opcional)")
    verify_ssl = _yes("Validar certificado TLS?", True)
    allow_write = _yes("Habilitar operacoes de escrita ADT neste perfil DEV?", False)
    profile = profiles.save_profile(
        profile_id, url=url, client=sap_client, username=sap_user,
        language=language, ca_bundle=ca_bundle, verify_ssl=verify_ssl,
        allow_write=allow_write,
    )
    first = input(f"Senha SAP para {profile['profile_id']} / {sap_user} (visível; pode colar): ")
    second = input("Repita a senha SAP (visível; pode colar): ")
    if not first or first != second:
        raise profiles.ProfileError("As senhas estão vazias ou não coincidem. O perfil foi salvo; execute set-password para cadastrar a senha.")
    profiles.set_password(profile, first)
    print(f"Ambiente {profile['profile_id']} cadastrado em {profiles.profiles_path()}")
    print("Senha armazenada no cofre local. Nenhuma conexão foi feita ao SAP.")
    print("Abra uma conversa nova e use /init para selecionar o ambiente e testar a conexão.")


def set_password(profile_id: str) -> None:
    profile = profiles.resolve_profile(profile_id)
    first = input(f"Senha SAP para {profile['profile_id']} / {profile['username']} (visível; pode colar): ")
    second = input("Repita a senha SAP (visível; pode colar): ")
    if not first or first != second:
        raise profiles.ProfileError("As senhas estão vazias ou não coincidem. Nenhuma senha foi salva.")
    profiles.set_password(profile, first)
    print(f"Senha armazenada no cofre local para {profile['profile_id']}.")


def show_profiles() -> None:
    rows = profiles.available_profiles()
    if not rows:
        print("Nenhum ambiente cadastrado. Execute: python sap_adt_mcp_setup.py configure")
        return
    for item in rows:
        print(
            f"{item['profile_id']}: {item['url']} | mandante {item.get('client') or '-'} | "
            f"usuário {profiles.masked_user(item.get('username', ''))} | "
            f"escrita {'SIM' if item.get('allow_write') else 'não'}"
        )


def _host_config_path(client: str) -> Path:
    if client == "cursor":
        return Path.home() / ".cursor" / "mcp.json"
    if client == "claude-desktop":
        if os.name == "nt":
            root = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming"))
            return root / "Claude" / "claude_desktop_config.json"
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
        return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"
    raise ValueError(client)


def _require_node_runtime() -> None:
    node = shutil.which("node")
    npx = shutil.which("npx")
    if not node or not npx:
        raise profiles.ProfileError(
            "Node.js e npx não foram encontrados. Instale Node.js 24.11.1 ou superior "
            "em https://nodejs.org/en/download/ e abra um terminal novo."
        )
    result = subprocess.run([node, "--version"], text=True, capture_output=True, check=False)
    if result.returncode:
        raise profiles.ProfileError("Não consegui verificar a versão do Node.js.")
    version_text = result.stdout.strip().lstrip("v").split("-")[0]
    try:
        version = tuple(int(part) for part in version_text.split("."))
    except ValueError as exc:
        raise profiles.ProfileError(f"Versão do Node.js inesperada: {version_text!r}.") from exc
    if version < MIN_NODE_VERSION:
        raise profiles.ProfileError(
            f"Encontrado Node.js {version_text}; este conjunto de MCPs precisa de Node.js "
            "24.11.1 ou superior. Atualize em https://nodejs.org/en/download/ e tente novamente."
        )


def _npx_launch(package: str, extra_args: tuple[str, ...] = ()) -> tuple[str, list[str]]:
    npx_args = ["--yes", package, *extra_args]
    if os.name == "nt":
        # cmd.exe needs the full npx command as the argument following /c.
        return "cmd", ["/c", "npx " + " ".join(npx_args)]
    return "npx", npx_args


def _server_configs() -> dict[str, dict[str, object]]:
    python = Path(sys.executable).resolve()
    servers: dict[str, dict[str, object]] = {
        SERVER_NAME: {"type": "stdio", "command": str(python), "args": [str(SERVER_SCRIPT)]},
        "abap-docs": {"type": "http", "url": DOCS_SERVER_URL},
    }
    for name, package, extra_args in NPM_MCP_SERVERS:
        command, args = _npx_launch(package, extra_args)
        servers[name] = {"type": "stdio", "command": command, "args": args}
    return servers


def _codex_config_path() -> Path:
    codex_home = Path(os.getenv("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    return codex_home / "config.toml"


def _write_codex_host_config() -> tuple[Path, list[str], list[str]]:
    path = _codex_config_path()
    if path.exists():
        try:
            config = tomlkit.parse(path.read_text(encoding="utf-8"))
        except (OSError, tomlkit.exceptions.ParseError) as exc:
            raise profiles.ProfileError(f"Não consegui ler {path}; não alterei o arquivo: {exc}") from exc
    else:
        config = tomlkit.document()

    servers = config.get("mcp_servers")
    if servers is None:
        servers = tomlkit.table()
        config.add("mcp_servers", servers)
    elif not isinstance(servers, (tomlkit.items.Table, tomlkit.items.InlineTable)):
        raise profiles.ProfileError(f"A seção mcp_servers em {path} não é uma tabela; não alterei o arquivo.")

    added: list[str] = []
    preserved: list[str] = []
    npm_names = {item[0] for item in NPM_MCP_SERVERS}
    for name, server_config in _server_configs().items():
        desired = {key: value for key, value in server_config.items() if key != "type"}
        if name in npm_names:
            desired["startup_timeout_sec"] = 300
        existing = servers.get(name)
        if existing is not None and hasattr(existing, "unwrap") and existing.unwrap() == desired:
            print(f"{name}: já configurado; mantido.")
            preserved.append(name)
            continue
        if existing is not None and not _yes(f"{name} já existe em {path}. Substituir essa entrada?", False):
            print(f"{name}: configuração existente preservada.")
            preserved.append(name)
            continue
        entry = tomlkit.table()
        for key, value in desired.items():
            entry.add(key, value)
        servers[name] = entry
        added.append(name)

    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(tomlkit.dumps(config), encoding="utf-8", newline="")
        os.replace(temp, path)
    return path, added, preserved


def _write_json_host_config(client: str) -> tuple[Path, list[str], list[str]]:
    path = _host_config_path(client)
    if path.exists():
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise profiles.ProfileError(f"Não consegui ler {path}; não alterei o arquivo: {exc}") from exc
    else:
        config = {}
    if not isinstance(config, dict):
        raise profiles.ProfileError(f"Formato inesperado em {path}; não alterei o arquivo.")
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise profiles.ProfileError(f"A chave mcpServers em {path} não é um objeto; não alterei o arquivo.")
    added: list[str] = []
    preserved: list[str] = []
    for name, server_config in _server_configs().items():
        desired = (
            {key: value for key, value in server_config.items() if key != "type"}
            if client == "cursor" else server_config
        )
        if name in servers:
            if servers[name] == desired:
                print(f"{name}: já configurado; mantido.")
                preserved.append(name)
                continue
            if not _yes(f"{name} já existe em {path}. Substituir essa entrada?", False):
                print(f"{name}: configuração existente preservada.")
                preserved.append(name)
                continue
        servers[name] = desired
        added.append(name)

    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    return path, added, preserved


def _cli_server_command(client: str, path: str, name: str,
                        server_config: dict[str, object]) -> list[str]:
    if server_config.get("type") == "http":
        url = str(server_config["url"])
        return [path, "mcp", "add", "--transport", "http", "--scope", "user", name, url]

    command = str(server_config["command"])
    args = [str(item) for item in server_config.get("args", [])]
    return [path, "mcp", "add", "--scope", "user", "--transport", "stdio",
            name, "--", command, *args]


def _register_cli_server(client: str, path: str, name: str,
                         server_config: dict[str, object], already_listed: bool) -> bool:
    executable = "claude"
    if already_listed:
        prompt = f"{name} já está registrado no {executable}. Remover e registrar novamente?"
        if not _yes(prompt, False):
            print(f"{name}: registro existente preservado.")
            return False
        remove_command = [path, "mcp", "remove", name]
        if client == "claude-code":
            remove_command += ["--scope", "user"]
        removed = subprocess.run(remove_command, text=True, capture_output=True, check=False)
        if removed.returncode:
            details = (removed.stderr or removed.stdout).strip()
            raise profiles.ProfileError(f"Não consegui remover {name} antes de atualizá-lo: {details}")

    result = subprocess.run(_cli_server_command(client, path, name, server_config),
                            text=True, capture_output=True, check=False)
    if result.returncode:
        details = (result.stderr or result.stdout).strip()
        raise profiles.ProfileError(f"O cliente recusou o registro de {name} ({result.returncode}): {details}")
    if result.stdout.strip():
        print(result.stdout.strip())
    return True


def _register_cli_host(client: str) -> None:
    executable = "claude"
    path = shutil.which(executable)
    if not path:
        raise profiles.ProfileError(
            "Não encontrei o comando claude (Claude Code CLI). Instale o Claude Code, abra um PowerShell novo "
            "e repita o cadastro. Instruções: https://code.claude.com/docs/en/quickstart"
        )
    registered: list[str] = []
    preserved: list[str] = []
    failures: list[str] = []
    server_configs = _server_configs()
    listing = subprocess.run([path, "mcp", "list"], text=True, capture_output=True, check=False)
    listing_text = listing.stdout + listing.stderr
    existing_names = {
        name for name in server_configs
        if re.search(rf"(?m)^\s*{re.escape(name)}(?:\s|:|$)", listing_text)
    }
    if listing.returncode:
        print(f"Aviso: não consegui consultar os MCPs já registrados no {executable}; vou tentar adicioná-los.")
    for name, server_config in server_configs.items():
        try:
            if _register_cli_server(client, path, name, server_config, name in existing_names):
                registered.append(name)
                existing_names.add(name)
            else:
                preserved.append(name)
        except profiles.ProfileError as exc:
            failures.append(str(exc))
    if registered:
        print("Registrados: " + ", ".join(registered))
    if preserved:
        print("Mantidos como estavam: " + ", ".join(preserved))
    if failures:
        raise profiles.ProfileError("Alguns servidores não foram registrados:\n- " + "\n- ".join(failures))


def register_host(client: str) -> None:
    normalized = client.strip().lower()
    if normalized not in {"cursor", "claude-desktop", "codex", "claude-code"}:
        raise profiles.ProfileError("Cliente inválido. Use codex, claude-code, claude-desktop ou cursor.")
    _require_node_runtime()
    if normalized == "codex":
        path, added, preserved = _write_codex_host_config()
        if added:
            print("Registrados em " + str(path) + ": " + ", ".join(added))
        if preserved:
            print("Mantidos como estavam: " + ", ".join(preserved))
        if not added:
            print("Nenhuma alteração necessária na configuração.")
    elif normalized in {"cursor", "claude-desktop"}:
        path, added, preserved = _write_json_host_config(normalized)
        if added:
            print("Registrados em " + str(path) + ": " + ", ".join(added))
        if preserved:
            print("Mantidos como estavam: " + ", ".join(preserved))
        if not added:
            print("Nenhuma alteração necessária na configuração.")
    elif normalized == "claude-code":
        _register_cli_host(normalized)
    print("Os pacotes npm serão baixados pelo npx na primeira inicialização de cada servidor local.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Configuração local do SAP ABAP MCP")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("configure", help="cadastra ambiente e senha no cofre local")
    sub.add_parser("list", help="lista ambientes SAP cadastrados")
    password_parser = sub.add_parser("set-password", help="atualiza senha no cofre local")
    password_parser.add_argument("--environment", required=True)
    remove_parser = sub.add_parser("remove", help="remove perfil e credencial local")
    remove_parser.add_argument("--environment", required=True)
    host_parser = sub.add_parser("register-host", help="registra o conjunto de servidores MCP em um cliente")
    host_parser.add_argument("--client", required=True,
                             choices=["codex", "claude-code", "claude-desktop", "cursor"])
    args = parser.parse_args()
    try:
        if args.action == "configure":
            configure_environment()
        elif args.action == "list":
            show_profiles()
        elif args.action == "set-password":
            set_password(args.environment)
        elif args.action == "remove":
            profiles.remove_profile(args.environment)
            print(f"Ambiente {args.environment.upper()} e credencial local removidos.")
        elif args.action == "register-host":
            register_host(args.client)
        return 0
    except (profiles.ProfileError, OSError) as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
