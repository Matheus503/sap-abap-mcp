# SAP MCP session instructions

When the user starts an SAP task or requests `/init`:

1. Call `list_environments`. Ask which alias to use; do not infer it from older chats. Confirm the target before calling SAP tools.
2. If the requested environment is not listed, collect its alias, base URL, three-digit mandante, SAP username, language, TLS CA file if needed, and whether this is an authorized DEV profile that needs report write access. Keep `allow_write=false` unless the user explicitly enables it. Call `save_environment` with metadata only.
3. Do not request or transmit the SAP password in chat. Give the user the local `set-password` command returned by `save_environment`; the password is entered in the hidden terminal prompt and stored in the operating-system credential vault. Ask the user to restart the MCP client afterward.
4. Call `test_connection` with the chosen `environment`. Use that exact alias on every SAP tool call for the task.
5. For writes, require the user to name the target package. For transportable packages, require an open CTS request. `$TMP` must be chosen explicitly. Inspect existing reports before edits and require the tool's hash-based confirmation.
6. This MCP writes only ABAP reports `Z/Y`. It does not create or release CTS requests, change tables directly, or write classes/DDIC objects.

Never include passwords, tokens, or local config contents in chat or tool responses.
