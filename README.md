# Orbit Plugins (`ibreez3/orbit-plugins`)

Official & community online plugin registry for **Orbit / Hostwren SSH Terminal** implementing **OPP v1.0 / v1.1** (`orbit.plugin/v1` and `orbit.plugin/v1.1`).

## Registry Index URL

Orbit automatically connects to the official registry index:

```
https://raw.githubusercontent.com/ibreez3/orbit-plugins/main/registry.json
```

Enterprise teams can also fork this repository, host their own internal `registry.json` (by passing `--base-url`), and add the URL inside Orbit's **Settings → Plugins → Registry Sources**.

## Official Plugins

| Plugin ID | Version | Runtime | Capabilities |
| :--- | :--- | :--- | :--- |
| `com.orbit.docker` | `1.1.1` | L2 JSON-RPC | Remote Docker workbench: Containers (exec/logs/inspect/start/stop/restart/rm/stats + batch ops), Images (pull/history/rmi/prune + batch delete), Compose (batch up/restart/stop), Volumes & Networks (batch delete), System DF & Prune |
| `com.orbit.k8s` | `1.0.1` | L2 JSON-RPC | Dual-mode Kubernetes management (`ssh_kubectl` & `local_kube` with mTLS/Vault Token), L3 right-dock operations console, and 12 4-layer capability-bounded AI Agent MCP tools |
| `com.orbit.testing` | `0.1.0` | L2 OPP v1.1 Daemon + WebView | API debugging & infinite-canvas DAG functional testing workbench over SSH tunnels (prebuilt macOS arm64 + Windows x64 binaries distributed via GitHub Releases; requires Hostwren `>= 0.2.0`) |
| `com.orbit.aliyun` | `1.0.0` | L2 JSON-RPC | Aliyun ECS inventory sync, security group one-click local IP allowlisting, instance reboot |
| `com.orbit.tencent` | `1.0.0` | L2 JSON-RPC | Tencent Cloud CVM inventory sync (native TC3-HMAC-SHA256), instance lifecycle |
| `com.orbit.jmeter` | `1.0.0` | L2 JSON-RPC | Single-node & distributed (Master-Slave) JMeter non-GUI load testing over SSH/SFTP, live progress polling, and one-click local HTML report pull/open |
| `com.orbit.log-pack` | `1.0.0` | L1 Declarative | Zero-code YAML terminal log highlights & Linux/Docker/K8s troubleshooting snippets |

## Installing Custom / Third-Party Plugins in Orbit

Users can install plugins developed by anyone in three ways:

1. **Online Registry**: Browse & install directly from **Settings → Plugins → Online Market** (or add a custom `registry.json` source).
2. **Direct GitHub / Archive URL**: Paste a GitHub repo link (e.g. `https://github.com/user/my-orbit-plugin`) or direct `.tar.gz` / `.zip` archive URL in **Install from URL**.
3. **Local Folder / Archive Import**: Import a local plugin directory (containing `manifest.yaml`) or `.tar.gz` / `.zip` bundle directly from disk.

## Contributing a Community Plugin

See [CONTRIBUTING.md](./CONTRIBUTING.md) and the starter scaffolds in `starter-templates/`.
