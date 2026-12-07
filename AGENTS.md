# SAP MCP session instructions

## Select the MCP by task

- Use `sap-abap-mcp` for ABAP work on a selected SAP environment, including ADT discovery, repository reads, and explicitly authorized writes.
- Use `abap-docs` for external ABAP documentation research; it does not connect to or change the selected SAP system.
- Use `ui5-mcp-server` and `ui5-webcomponents-mcp` for SAPUI5/OpenUI5 and UI5 Web Components projects.
- Use `fiori-mcp` for SAP Fiori application generation or changes.
- Use `cds-mcp` for SAP CAP/CDS models and documentation; it does not replace ABAP CDS tools.
- Use `mdk-mcp` for SAP Mobile Development Kit projects.

These complementary servers do not add typed SAP ADT workflows for classic Dynpro screens, GUI Status, DDIC, or ABAP enhancements. Check `OBJECT_CAPABILITIES.md` and backend ADT discovery before choosing a write path.

When the user starts an SAP task or requests `/init`:

1. Call `list_environments`. Ask which alias to use; do not infer it from older chats. Confirm the target before calling SAP tools.
2. If the requested environment is not listed, collect its alias, base URL, three-digit mandante, SAP username, language, TLS CA file if needed, and whether this is an authorized DEV profile that needs write access. Keep `allow_write=false` unless the user explicitly enables it. Call `save_environment` with metadata only.
3. Do not request or transmit the SAP password in chat. Give the user the local `set-password` command returned by `save_environment`; the password is entered in the hidden terminal prompt and stored in the operating-system credential vault. Ask the user to restart the MCP client afterward.
4. Call `test_connection` with the chosen `environment`. Use that exact alias on every SAP tool call for the task.
5. For typed writes, require the user to name the target package. For transportable packages, require an open CTS request. `$TMP` must be chosen explicitly. Inspect existing objects before edits and require the tool's hash-based confirmation.
6. Before proposing a write, call `list_object_capabilities` and prefer a typed operation marked implemented. Typed adapters support reports, classes, and interfaces in the customer `Z/Y` namespace. Class edits can target `main`, `definitions`, `implementations`, `macros`, or `testclasses`; interface edits target `main`.
7. For other ADT-supported work, use `get_adt_discovery` to identify the backend service, then `adt_request` only within `/sap/bc/adt/*`. Before every mutating raw call, show the exact SAP environment, HTTP method, path, parameters, payload, object, package and request (when applicable), and obtain the user's explicit authorization for that call. After authorization, call once without `confirmation` to obtain the fingerprint (this does not send the SAP request), then repeat unchanged arguments with the returned `CONFIRMAR ADT <METODO> <HASH_12>`. Do not infer payloads or declare success without checking the ADT response and required activation/state afterward. Never use this tool for non-ADT URLs.
8. A raw ADT request can create, change, activate, delete or execute objects and may have business effects. Do not make those calls without explicit user authorization. SAP authorizations and services enabled on the selected backend remain decisive.

Never include passwords, tokens, or local config contents in chat or tool responses.
