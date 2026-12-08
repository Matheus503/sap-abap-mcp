"""Local, per-user SAP connection profiles for the SAP ADT MCP starter.

Only non-secret connection metadata is stored in this file. Passwords are kept in
the operating-system credential store through `keyring`.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

SERVICE_NAME = "sap-adt-mcp"
PROFILE_ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,39}$")


class ProfileError(RuntimeError):
    pass


def config_dir() -> Path:
    override = os.getenv("SAP_ADT_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        root = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
        return root / "sap-adt-mcp"
    if __import__("sys").platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "sap-adt-mcp"
    return Path(os.getenv("XDG_CONFIG_HOME", Path.home() / ".config")) / "sap-adt-mcp"


def profiles_path() -> Path:
    return config_dir() / "profiles.json"


def _canonical_id(value: str) -> str:
    profile_id = (value or "").strip().upper()
    if not PROFILE_ID_RE.fullmatch(profile_id):
        raise ProfileError(
            "Alias do ambiente inválido. Use de 2 a 40 caracteres, começando por letra ou número e contendo "
            "apenas A-Z, 0-9, _ ou -. Não use espaços; exemplo: S4HANA_DEV."
        )
    return profile_id


def _validate_url(value: str) -> str:
    url = (value or "").strip().rstrip("/")
    parsed = urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in {"", "/"}):
        raise ProfileError(
            "URL base inválida. Inclua http:// ou https:// (ex.: https://sap.exemplo.com), "
            "sem usuário, senha ou caminho ADT (/sap/...)."
        )
    return url


def _read_file() -> dict[str, dict]:
    path = profiles_path()
    if not path.exists():
        return {}
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"Não foi possível ler {path}: {exc}") from exc
    rows = content.get("profiles", {}) if isinstance(content, dict) else {}
    if not isinstance(rows, dict):
        raise ProfileError(f"Formato inválido em {path}.")
    return {str(key).upper(): value for key, value in rows.items() if isinstance(value, dict)}


def load_profiles() -> list[dict]:
    return [dict(value, profile_id=key) for key, value in sorted(_read_file().items())]


def save_profile(profile_id: str, *, url: str, client: str, username: str,
                 language: str = "PT", ca_bundle: str = "", verify_ssl: bool = True,
                 allow_write: bool = False) -> dict:
    key = _canonical_id(profile_id)
    base = _validate_url(url)
    mandante = (client or "").strip()
    if not re.fullmatch(r"\d{3}", mandante):
        raise ProfileError("O mandante SAP deve ter três dígitos.")
    user = (username or "").strip()
    if not user or len(user) > 12:
        raise ProfileError("Informe um usuário SAP válido (até 12 caracteres).")
    lang = (language or "PT").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", lang):
        raise ProfileError("O idioma SAP deve ser um código de duas letras, como PT ou EN.")
    ca = str(Path(ca_bundle).expanduser()) if ca_bundle else ""
    profile = {
        "url": base,
        "client": mandante,
        "username": user,
        "language": lang,
        "ca_bundle": ca,
        "verify_ssl": bool(verify_ssl),
        "allow_write": bool(allow_write),
    }
    rows = _read_file()
    rows[key] = profile
    path = profiles_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="profiles-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"version": 1, "profiles": rows}, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        try:
            os.chmod(tmp_name, 0o600)
        except OSError:
            pass
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return dict(profile, profile_id=key)


def remove_profile(profile_id: str) -> None:
    key = _canonical_id(profile_id)
    rows = _read_file()
    profile = rows.pop(key, None)
    if profile is None:
        raise ProfileError(f"Ambiente {key} não encontrado.")
    path = profiles_path()
    if rows:
        path.write_text(json.dumps({"version": 1, "profiles": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        path.unlink(missing_ok=True)
    delete_password(key, str(profile.get("username", "")))


def _legacy_profile() -> dict | None:
    url = os.getenv("SAP_URL", "").strip()
    user = os.getenv("SAP_USER", "").strip()
    if not url or not user:
        return None
    profile_id = (os.getenv("SAP_PROFILE") or "LEGACY").strip().upper()
    return {
        "profile_id": profile_id,
        "url": url.rstrip("/"),
        "client": os.getenv("SAP_CLIENT", "").strip(),
        "username": user,
        "language": os.getenv("SAP_LANGUAGE", "PT").strip().upper() or "PT",
        "ca_bundle": os.getenv("SAP_CA_BUNDLE", "").strip(),
        "verify_ssl": os.getenv("SAP_VERIFY_SSL", "true").lower() != "false",
        "allow_write": os.getenv("SAP_ALLOW_WRITE", "false").strip().lower() == "true",
        "legacy": True,
    }


def resolve_profile(profile_id: str | None = None) -> dict:
    rows = {row["profile_id"]: row for row in load_profiles()}
    legacy = _legacy_profile()
    if profile_id:
        key = _canonical_id(profile_id)
        if key in rows:
            return rows[key]
        if legacy and key == legacy["profile_id"]:
            return legacy
        raise ProfileError(f"Ambiente {key} não cadastrado. Use list_environments ou configure um ambiente.")
    if legacy and legacy["profile_id"] not in rows:
        rows[legacy["profile_id"]] = legacy
    if len(rows) == 1:
        return next(iter(rows.values()))
    if not rows:
        raise ProfileError("Nenhum ambiente SAP configurado. Cadastre um com save_environment no chat ou sap_adt_mcp_setup.py.")
    names = ", ".join(sorted(rows))
    raise ProfileError(f"Há vários ambientes configurados. Informe o parâmetro environment: {names}.")


def available_profiles() -> list[dict]:
    rows = {row["profile_id"]: row for row in load_profiles()}
    legacy = _legacy_profile()
    if legacy and legacy["profile_id"] not in rows:
        rows[legacy["profile_id"]] = legacy
    return [rows[key] for key in sorted(rows)]


def password_account(profile: dict) -> str:
    return f"{profile['profile_id']}:{profile['username'].upper()}"


def get_password(profile: dict) -> str | None:
    env_password = os.getenv("SAP_PASSWORD")
    if env_password and (profile.get("legacy") or os.getenv("SAP_USE_ENV_PASSWORD") == "true"):
        return env_password
    try:
        import keyring
        saved = keyring.get_password(SERVICE_NAME, password_account(profile))
        if saved is None and profile.get("legacy") and not os.getenv("SAP_PROFILE"):
            return keyring.get_password(SERVICE_NAME, profile["username"])
        return saved
    except Exception:
        return None


def set_password(profile: dict, password: str) -> None:
    try:
        import keyring
        keyring.set_password(SERVICE_NAME, password_account(profile), password)
    except Exception as exc:
        raise ProfileError(f"Não foi possível gravar a senha no cofre do sistema: {exc}") from exc


def delete_password(profile_id: str, username: str) -> None:
    try:
        import keyring
        keyring.delete_password(SERVICE_NAME, f"{profile_id}:{username.upper()}")
    except Exception:
        pass


def masked_user(username: str) -> str:
    value = username or ""
    if len(value) < 3:
        return "*" * len(value)
    return value[0] + "*" * (len(value) - 2) + value[-1]
