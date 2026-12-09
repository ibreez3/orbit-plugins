# Contributing a Plugin to Orbit Plugins

We welcome community plugins following the **Orbit Plugin Protocol (OPP v1.0)** specification.

## Plugin Structure

Create a directory under `plugins/<reverse-dns-id>/` (e.g., `plugins/com.yourname.redis/`):

```text
plugins/com.yourname.example/
├── manifest.yaml        # Required: OPP v1.0 manifest (id must match folder name)
└── bin/
    └── main.py          # Optional (required for runtime.type: process)
```

### L1 Declarative Plugin (Zero Code)

Only `manifest.yaml` is required (`runtime.type: declarative`) to contribute terminal keyword highlight rules and command snippets.

### L2 Process Plugin (JSON-RPC 2.0 over stdio)

- Communicate over newline-delimited JSON-RPC 2.0 on `stdin` / `stdout`.
- Implement `initialize`, `panel.render`, `panel.action`, and optionally `inventory.sync`, `command.execute`, `ai.invokeTool`.
- Read secrets via `host.secrets.get` (stored encrypted in Orbit Vault — never hardcode credentials).
- Execute remote commands via `host.ssh.exec` (requires `ssh.exec` permission in `manifest.yaml`).
- Do not include symlinks in your plugin directory.

## Packaging & Validation Before Opening a PR

Run the build script locally to package your plugin into `dist/` and update `registry.json`:

```bash
python3 scripts/build_registry.py
python3 scripts/build_registry.py --check
```

Then commit your plugin folder, generated `dist/<id>-<version>.tar.gz`, and updated `registry.json`, and open a Pull Request!
