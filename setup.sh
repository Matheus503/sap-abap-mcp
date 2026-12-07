#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$project_dir"

python_bin="$(command -v python3 || true)"
if [[ -z "$python_bin" ]]; then
  echo "Python 3.11+ não foi encontrado. Instale-o e execute setup.sh novamente." >&2
  exit 1
fi
"$python_bin" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "Este pacote precisa de Python 3.11 ou superior." >&2
  exit 1
}

if [[ ! -x .venv/bin/python ]]; then
  "$python_bin" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo
echo "Escolha o cliente MCP para registrar:"
echo "1 - Codex"
echo "2 - Claude Code"
echo "3 - Claude Desktop"
echo "4 - Cursor"
read -r -p "Número (1-4): " selection
case "$selection" in
  1) client="codex" ;;
  2) client="claude-code" ;;
  3) client="claude-desktop" ;;
  4) client="cursor" ;;
  *) echo "Seleção inválida." >&2; exit 1 ;;
esac
.venv/bin/python sap_adt_mcp_setup.py register-host --client "$client"

read -r -p "Cadastrar um ambiente SAP agora? (s/N): " configure
if [[ "$configure" =~ ^[sSyY]$ ]]; then
  .venv/bin/python sap_adt_mcp_setup.py configure
fi

echo
echo "Setup concluído. Reinicie o cliente MCP, abra uma conversa nova e use /init."
