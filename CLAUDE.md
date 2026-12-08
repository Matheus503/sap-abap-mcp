# SAP MCP session instructions

## Select the MCP by task

- Use `sap-abap-mcp` for ABAP work on a selected SAP environment, including ADT discovery, repository reads, and explicitly authorized writes.
- Use `abap-docs` for external ABAP documentation research; it does not connect to or change the selected SAP system.
- Use `ui5-mcp-server` and `ui5-webcomponents-mcp` for SAPUI5/OpenUI5 and UI5 Web Components projects.
- Use `fiori-mcp` for SAP Fiori application generation or changes.
- Use `cds-mcp` for SAP CAP/CDS models and documentation; it does not replace ABAP CDS tools.
- Use `mdk-mcp` for SAP Mobile Development Kit projects.

These servers do not provide typed workflows for every SAP object. If no supported, validated workflow is available, tell the user briefly that the operation must be done manually.

When the user asks to start an SAP session or starts an SAP task:

1. Call `list_environments`. Ask which alias to use; do not infer it from older chats. Confirm the target before calling SAP tools.
2. If the requested environment is not listed, collect its alias, base URL, three-digit mandante, SAP username, language, TLS CA file if needed, and whether this is an authorized DEV profile that needs write access. Keep `allow_write=false` unless the user explicitly enables it. Call `save_environment` with metadata only.
3. Do not request or transmit the SAP password in chat. Give the user the local `set-password` command returned by `save_environment`; the password can be typed or pasted in the visible terminal prompt and is stored in the operating-system credential vault. Ask the user to restart the MCP client afterward.
4. Call `test_connection` with the chosen `environment`. Use that exact alias on every SAP tool call for the task.
5. For typed writes, require the user to name the target package. For transportable packages, require an open CTS request. `$TMP` must be chosen explicitly. Inspect existing objects before edits and require the tool's hash-based confirmation.
6. Before proposing a write, call `list_object_capabilities` and prefer a typed operation marked implemented. Typed adapters support reports, classes, and interfaces in the customer `Z/Y` namespace. Class edits can target `main`, `definitions`, `implementations`, `macros`, or `testclasses`; interface edits target `main`. When the user requests a test report without specifying a name or source, propose a descriptive available Z/Y name, generate matching source, check that the name is unused with `search_objects`, present the environment, name, description, source, package and request, and obtain explicit approval before calling `create_abap_program`.
7. For operations without a typed adapter, use `get_adt_discovery` and `adt_request` only when the exact endpoint and required workflow are available and understood. Never guess an endpoint or payload. If the service contract or workflow cannot be validated, tell the user briefly that the operation must be done manually.
8. A raw ADT request can create, change, activate, delete or execute objects and may have business effects. Do not make those calls without explicit user authorization. SAP authorizations and services enabled on the selected backend remain decisive.

Never include passwords, tokens, or local config contents in chat or tool responses.
