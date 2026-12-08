#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$project_dir"

node_bin="$(command -v node || true)"
npx_bin="$(command -v npx || true)"
if [[ -z "$node_bin" || -z "$npx_bin" ]]; then
  echo "Node.js/npx não foi encontrado. Instale Node.js 24.11.1 ou superior em https://nodejs.org/en/download/ e execute setup.sh novamente." >&2
  exit 1
fi
node_version="$("$node_bin" --version | sed 's/^v//')"
if ! "$node_bin" -e 'const [major, minor, patch] = process.versions.node.split(".").map(Number); process.exit(major > 24 || (major === 24 && (minor > 11 || (minor === 11 && patch >= 1))) ? 0 : 1)'; then
  echo "Encontrado Node.js $node_version; este conjunto de MCPs precisa de Node.js 24.11.1 ou superior. Atualize em https://nodejs.org/en/download/." >&2
  exit 1
fi

python_bin="$(command -v python3 || true)"
if [[ -z "$python_bin" ]]; then
  echo "Python 3.11+ não foi encontrado. Instale-o em https://www.python.org/downloads/ e execute setup.sh novamente." >&2
  exit 1
fi
"$python_bin" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "Este pacote precisa de Python 3.11 ou superior. Atualize em https://www.python.org/downloads/." >&2
  exit 1
}

if [[ ! -x .venv/bin/python ]]; then
  "$python_bin" -m venv .venv
fi
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt

echo
echo "Escolha o cliente para registrar o conjunto de servidores MCP:"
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
echo "Setup concluído. Reinicie o cliente MCP, abra uma conversa nova e envie: Inicie uma sessão SAP usando sap-abap-mcp."
