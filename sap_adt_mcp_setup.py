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
import unicodedata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import xml.etree.ElementTree as ET

import tomlkit

import sap_adt_profiles as profiles

SERVER_NAME = "sap-abap-mcp"
ROOT = Path(__file__).resolve().parent
SERVER_SCRIPT = ROOT / "sap_adt_mcp_write.py"
SKILLS_ROOT = ROOT / ".agents" / "skills"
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


def _saplogon_landscape_paths() -> list[Path]:
    candidates: list[Path] = []
    configured = os.getenv("SAPLOGON_LSXML_FILE", "").strip().strip('"')
    if configured:
        configured_path = Path(os.path.expandvars(configured)).expanduser()
        if configured_path.is_dir():
            candidates.extend((configured_path / "SAPUILandscape.xml",
                               configured_path / "SAPUILandscapeGlobal.xml"))
        else:
            candidates.append(configured_path)
            candidates.append(configured_path.parent / "SAPUILandscapeGlobal.xml")

    if os.name == "nt":
        roaming = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
        common = roaming / "SAP" / "Common"
        candidates.extend((common / "SAPUILandscape.xml", common / "SAPUILandscapeGlobal.xml"))

        cache = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        cache = cache / "SAP" / "SAP GUI" / "Cache" / "Landscape"
        if cache.is_dir():
            candidates.extend(sorted(cache.rglob("*.xml"))[:100])

        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\SAP\SAPLogon\Options") as key:
                value, _ = winreg.QueryValueEx(key, "LandscapeFileOnServer")
            configured_path = Path(os.path.expandvars(str(value).strip().strip('"'))).expanduser()
            candidates.append(configured_path)
        except (ImportError, OSError):
            pass

    paths: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            key = str(resolved).casefold()
            if resolved.is_file() and key not in seen:
                paths.append(resolved)
                seen.add(key)
        except OSError:
            continue
    return paths


def _saplogon_connections() -> list[dict[str, str]]:
    connections: list[dict[str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for path in _saplogon_landscape_paths():
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError):
            continue
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1].casefold() != "service":
                continue
            attrs = {key.casefold(): value.strip() for key, value in element.attrib.items()}
            if attrs.get("type", "").upper() != "SAPGUI":
                continue
            item = {
                "name": attrs.get("name", "").strip(),
                "systemid": attrs.get("systemid", "").strip(),
                "server": attrs.get("server", "").strip(),
                "msid": attrs.get("msid", "").strip(),
            }
            key = tuple(item[field].casefold() for field in ("name", "systemid", "server", "msid"))
            if key not in seen and (item["name"] or item["server"]):
                connections.append(item)
                seen.add(key)
    return sorted(connections, key=lambda item: (item["name"].casefold(), item["systemid"].casefold()))


def _choose_saplogon_connection() -> dict[str, str] | None:
    connections = _saplogon_connections()
    if not connections:
        print("Não encontrei destinos SAP Logon locais; informe a URL ADT manualmente.")
        return None

    print("Destinos encontrados no SAP Logon:")
    for index, item in enumerate(connections, start=1):
        system_id = f" | SID {item['systemid']}" if item["systemid"] else ""
        server = f" | {item['server']}" if item["server"] else " | message server"
        print(f"{index} - {item['name'] or item['systemid']}{system_id}{server}")
    print("0 - Informar a URL ADT manualmente")

    while True:
        selection = _ask("Selecione o destino SAP Logon").strip()
        if selection == "0":
            return None
        if selection.isdigit() and 1 <= int(selection) <= len(connections):
            return connections[int(selection) - 1]
        print(f"Escolha um número entre 0 e {len(connections)}.")


def _suggest_profile_alias(connection: dict[str, str] | None) -> str:
    if not connection:
        return ""
    raw = connection.get("name") or connection.get("systemid") or "SAP"
    ascii_name = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    alias = re.sub(r"[^A-Z0-9_-]+", "_", ascii_name.upper()).strip("_-")
    alias = re.sub(r"_+", "_", alias)[:40]
    if len(alias) < 2:
        alias = (alias + "_SAP")[:40]

    existing = {item["profile_id"] for item in profiles.available_profiles()}
    base = alias
    suffix_number = 2
    while alias in existing:
        suffix = f"_{suffix_number}"
        alias = base[:40 - len(suffix)] + suffix
        suffix_number += 1
    return alias


def _suggest_adt_url(connection: dict[str, str] | None) -> str:
    if not connection or connection.get("msid"):
        return ""
    server = connection.get("server", "").strip()
    match = re.fullmatch(r"(?P<host>\[[^\]]+\]|[^:/\\]+):(?P<port>\d{4,5})", server)
    if not match:
        return ""
    port = int(match.group("port"))
    if not 3200 <= port <= 3299:
        return ""
    host = match.group("host")
    instance_number = port - 3200
    # SAP defaults: dispatcher 32NN; ICM HTTPS convention 443NN. ICM ports can be customized.
    return f"https://{host}:443{instance_number:02d}"


def configure_environment() -> None:
    print("Cadastro local do ambiente SAP. Escrita ADT será habilitada e a validação TLS ficará desativada.")
    print("A senha ficará visível no terminal e pode ser colada.")
    connection = _choose_saplogon_connection()
    suggested_alias = _suggest_profile_alias(connection)
    alias_prompt = "Alias do ambiente (ex.: S4HANA_DEV; sem espaços)"
    profile_id = _ask(alias_prompt, suggested_alias).upper()
    suggested_url = _suggest_adt_url(connection)
    if suggested_url:
        print("URL sugerida pela conexão SAP Logon; se o ADT usa porta customizada ou Web Dispatcher, informe a URL correta.")
        url = _ask("URL base ADT (Enter aceita a sugestão; sem /sap/...)", suggested_url)
    else:
        url = _ask("URL base SAP ADT (inclua https:// ou http://; sem /sap/...)")
    sap_client = _ask("Mandante SAP (3 dígitos)")
    sap_user = _ask("Usuário SAP")
    language = _ask("Idioma SAP", "PT").upper()
    profile = profiles.save_profile(
        profile_id, url=url, client=sap_client, username=sap_user,
        language=language, ca_bundle="", verify_ssl=False, allow_write=True,
    )
    first = input(f"Senha SAP para {profile['profile_id']} / {sap_user} (visível; pode colar): ")
    second = input("Repita a senha SAP (visível; pode colar): ")
    if not first or first != second:
        raise profiles.ProfileError("As senhas estão vazias ou não coincidem. O perfil foi salvo; execute set-password para cadastrar a senha.")
    profiles.set_password(profile, first)
    print(f"Ambiente {profile['profile_id']} cadastrado em {profiles.profiles_path()}")
    print("Senha armazenada no cofre local. Nenhuma conexão foi feita ao SAP.")
    print("Abra uma conversa nova e envie: Inicie uma sessão SAP usando sap-abap-mcp.")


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
            config = json.loads(path.read_text(encoding="utf-8-sig"))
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
            "e repita o cadastro. Se você usa apenas o Claude Desktop, escolha a opção 3. "
            "Instruções: https://code.claude.com/docs/en/quickstart"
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


def _available_skills() -> list[Path]:
    if not SKILLS_ROOT.is_dir():
        raise profiles.ProfileError(f"Diretório de skills não encontrado: {SKILLS_ROOT}")
    skills = sorted(path for path in SKILLS_ROOT.iterdir() if path.is_dir() and not path.is_symlink())
    if not skills:
        raise profiles.ProfileError(f"Nenhuma skill encontrada em {SKILLS_ROOT}")
    for skill in skills:
        manifest = skill / "SKILL.md"
        if not manifest.is_file():
            raise profiles.ProfileError(f"Skill sem SKILL.md: {skill.name}")
        header = manifest.read_text(encoding="utf-8").split("---", 2)
        if len(header) < 3 or not re.search(rf"(?m)^name:\s*{re.escape(skill.name)}\s*$", header[1]):
            raise profiles.ProfileError(f"O campo name no frontmatter deve corresponder à pasta {skill.name}.")
    return skills


def _skill_snapshot(skill: Path) -> dict[str, bytes]:
    return {
        file.relative_to(skill).as_posix(): file.read_bytes()
        for file in skill.rglob("*") if file.is_file()
    }


def _copy_skills_to(destination_root: Path, skills: list[Path]) -> None:
    destination_root.mkdir(parents=True, exist_ok=True)
    for skill in skills:
        destination = destination_root / skill.name
        if destination.is_symlink():
            raise profiles.ProfileError(f"A skill destination is a symbolic link; refusing to write: {destination}")
        if destination.exists() and not destination.is_dir():
            raise profiles.ProfileError(f"A skill destination exists and is not a directory: {destination}")
        source_files = _skill_snapshot(skill)
        existing_files = _skill_snapshot(destination) if destination.is_dir() else {}
        if source_files == existing_files:
            print(f"Skill {skill.name}: já instalada.")
            continue
        if existing_files and not _yes(
            f"A skill {skill.name} já existe em {destination}. Atualizar os arquivos do projeto?", False
        ):
            print(f"Skill {skill.name}: instalação existente preservada.")
            continue
        for relative, content in source_files.items():
            target = destination / Path(relative)
            if target.is_symlink():
                raise profiles.ProfileError(f"Um arquivo da skill de destino é um link simbólico: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        print(f"Skill {skill.name}: instalada em {destination}.")


def _package_skills_for_claude_desktop(skills: list[Path]) -> Path:
    output = ROOT / "dist" / "claude-skills"
    output.mkdir(parents=True, exist_ok=True)
    for skill in skills:
        archive = output / f"{skill.name}.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for file in skill.rglob("*"):
                if file.is_file():
                    bundle.write(file, f"{skill.name}/{file.relative_to(skill).as_posix()}")
        print(f"Skill {skill.name}: pacote criado em {archive}.")
    return output


def install_skills(client: str) -> None:
    skills = _available_skills()
    names = ", ".join(skill.name for skill in skills)
    if client == "codex":
        print(f"Skills disponíveis no projeto em {SKILLS_ROOT}: {names}. Abra o repositório no Codex.")
    elif client == "cursor":
        print(f"Skills disponíveis no projeto em {SKILLS_ROOT}: {names}. Abra o repositório no Cursor.")
    elif client == "claude-code":
        _copy_skills_to(Path.home() / ".claude" / "skills", skills)
    elif client == "claude-desktop":
        output = _package_skills_for_claude_desktop(skills)
        print(
            "No Claude Desktop, importe cada ZIP em Customize > Skills > + > Create skill > "
            f"Upload a skill. Os arquivos estão em {output}."
        )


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
    install_skills(normalized)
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
