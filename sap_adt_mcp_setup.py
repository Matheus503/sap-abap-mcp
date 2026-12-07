#!/usr/bin/env python3
"""Interactive local setup for the SAP ADT MCP starter."""
from __future__ import annotations

import argparse
import getpass
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import sap_adt_profiles as profiles

SERVER_NAME = "sap-abap-mcp"
ROOT = Path(__file__).resolve().parent
SERVER_SCRIPT = ROOT / "sap_adt_mcp_write.py"


def _yes(prompt: str, default: bool = False) -> bool:
    suffix = " [S/n] " if default else " [s/N] "
    answer = input(prompt + suffix).strip().lower()
    return default if not answer else answer in {"s", "sim", "y", "yes"}


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(prompt + suffix + ": ").strip()
    return value or default


def configure_environment() -> None:
    print("Cadastro local do ambiente SAP. A senha será digitada sem aparecer na tela.")
    profile_id = _ask("Alias curto do ambiente (ex.: DEV_EXEMPLO)").upper()
    url = _ask("URL base do SAP (https://host, sem /sap/...)")
    sap_client = _ask("Mandante SAP (3 dígitos)")
    sap_user = _ask("Usuário SAP")
    language = _ask("Idioma SAP", "PT").upper()
    ca_bundle = _ask("Arquivo CA corporativa .pem (opcional)")
    verify_ssl = _yes("Validar certificado TLS?", True)
    allow_write = _yes("Habilitar escrita de reports Z/Y neste perfil DEV?", False)
    profile = profiles.save_profile(
        profile_id, url=url, client=sap_client, username=sap_user,
        language=language, ca_bundle=ca_bundle, verify_ssl=verify_ssl,
        allow_write=allow_write,
    )
    first = getpass.getpass(f"Senha SAP para {profile['profile_id']} / {sap_user}: ")
    second = getpass.getpass("Repita a senha SAP: ")
    if not first or first != second:
        raise profiles.ProfileError("As senhas estão vazias ou não coincidem. O perfil foi salvo; execute set-password para cadastrar a senha.")
    profiles.set_password(profile, first)
    print(f"Ambiente {profile['profile_id']} cadastrado em {profiles.profiles_path()}")
    print("Senha armazenada no cofre local. Nenhuma conexão foi feita ao SAP.")
    print("Abra uma conversa nova e use /init para selecionar o ambiente e testar a conexão.")


def set_password(profile_id: str) -> None:
    profile = profiles.resolve_profile(profile_id)
    first = getpass.getpass(f"Senha SAP para {profile['profile_id']} / {profile['username']}: ")
    second = getpass.getpass("Repita a senha SAP: ")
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


def _write_json_host_config(client: str) -> tuple[Path, bool]:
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
    if SERVER_NAME in servers and not _yes(f"{SERVER_NAME} já existe em {path}. Substituir essa entrada?", False):
        return path, False
    python = Path(sys.executable).resolve()
    servers[SERVER_NAME] = {"command": str(python), "args": [str(SERVER_SCRIPT)]}
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)
    return path, True


def _register_cli_host(client: str) -> bool:
    executable = "codex" if client == "codex" else "claude"
    path = shutil.which(executable)
    if not path:
        raise profiles.ProfileError(f"Não encontrei o comando {executable}. Instale/inicie esse cliente e repita o cadastro.")
    existing = subprocess.run([path, "mcp", "list"], text=True, capture_output=True, check=False)
    if existing.returncode == 0 and SERVER_NAME in (existing.stdout + existing.stderr):
        if not _yes(f"{SERVER_NAME} já está registrado. Remover e registrar novamente?", False):
            print("Registro existente preservado. Se a pasta do projeto mudou, remova esse servidor no cliente e repita o setup.")
            return False
        removed = subprocess.run([path, "mcp", "remove", SERVER_NAME], text=True,
                                  capture_output=True, check=False)
        if removed.returncode:
            details = (removed.stderr or removed.stdout).strip()
            raise profiles.ProfileError(f"Não consegui substituir o registro existente: {details}")
    command = [path]
    if client == "codex":
        command += ["mcp", "add", SERVER_NAME, "--", sys.executable, str(SERVER_SCRIPT)]
    else:
        command += ["mcp", "add", "--scope", "user", "--transport", "stdio",
                    SERVER_NAME, "--", sys.executable, str(SERVER_SCRIPT)]
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode:
        details = (result.stderr or result.stdout).strip()
        raise profiles.ProfileError(f"O cliente recusou o registro MCP ({result.returncode}): {details}")
    if result.stdout.strip():
        print(result.stdout.strip())
    return True


def register_host(client: str) -> None:
    normalized = client.strip().lower()
    if normalized in {"cursor", "claude-desktop"}:
        path, changed = _write_json_host_config(normalized)
        if not changed:
            print("Configuração existente preservada.")
            return
    elif normalized in {"codex", "claude-code"}:
        if _register_cli_host(normalized):
            print(f"MCP {SERVER_NAME} registrado no {normalized}.")
        return
    else:
        raise profiles.ProfileError("Cliente inválido. Use codex, claude-code, claude-desktop ou cursor.")
    print(f"MCP {SERVER_NAME} registrado em {path}.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Configuração local do SAP ABAP MCP")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("configure", help="cadastra ambiente e senha no cofre local")
    sub.add_parser("list", help="lista ambientes SAP cadastrados")
    password_parser = sub.add_parser("set-password", help="atualiza senha no cofre local")
    password_parser.add_argument("--environment", required=True)
    remove_parser = sub.add_parser("remove", help="remove perfil e credencial local")
    remove_parser.add_argument("--environment", required=True)
    host_parser = sub.add_parser("register-host", help="registra o servidor MCP em um cliente")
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
