# Server Composition, Transforms, CodeMode, Proxy, Clients, and CLI

Contents:

- [Providers and Transforms](#providers-and-transforms)
- [CodeMode](#codemode)
- [Upstream Proxy and OpenAPI Import](#upstream-proxy-and-openapi-import)
- [Multi-Transport Clients and Client OAuth](#multi-transport-clients-and-client-oauth)
- [Developer CLI](#developer-cli)

## Providers and Transforms

Compose multiple MCP servers, proxies, and OpenAPI catalogs onto one `LitestarMCP` or `MCP` instance via `MCPConfig(providers=[...], transforms=[...])` or `.mount(...)`, `.add_provider(...)`, and `.add_transform(...)`:

- **Providers (`litestar_mcp.mcp.providers`):** `LocalProvider`, `MountedServerProvider` (created by `mount()`), `ProxyProvider` (`create_proxy()`), `OpenAPIProvider` (`import_openapi()`), and `ScopedProvider`.
- **Transforms (`litestar_mcp.mcp.transforms`):** `Namespace("prefix")`, `ToolTransform`, `Visibility`, `VersionFilter`, and `CodeMode`.

Tools from mounted servers execute inline on every protocol version instead of returning nested tasks.

```python
from litestar_mcp import LitestarMCP, MCP, MCPConfig, Namespace, VersionFilter

sub_mcp = MCP("billing")


@sub_mcp.tool(name="get_invoice", version="2.0.0")
def get_invoice(invoice_id: str) -> dict[str, str]:
    return {"invoice_id": invoice_id, "status": "paid"}


root_plugin = LitestarMCP(MCPConfig(name="Gateway MCP", transforms=[VersionFilter(min_version="2.0.0")]))
root_plugin.mount(sub_mcp, namespace="billing", transforms=[Namespace("v2")])
```

## CodeMode

`CodeMode(CodeModeConfig(...))` (`litestar_mcp.mcp.codemode`) collapses large tool catalogs behind `search_tools`, `get_tool_schema`, and `execute_code` with AST-bounded execution (`max_code_bytes=8192`, `max_ast_nodes=200`, `max_ast_depth=32`, `max_tool_calls=16`, `max_loop_iterations=1000`, `timeout_seconds=10.0`). `execute_code` runs target tools inline on every protocol version. Set `enable_execute=False` for discovery-only mode or `passthrough_tools=("health_check",)` to keep selected tools directly callable.

## Upstream Proxy and OpenAPI Import

### Remote MCP Proxy

```python
from litestar_mcp import HeaderForwardingPolicy, OutboundURLPolicy, create_proxy

upstream_provider = create_proxy(
    "https://tools.example.com/mcp",
    namespace="remote",
    allowed_hosts=("tools.example.com",),
    url_policy=OutboundURLPolicy(allowed_hosts=("tools.example.com",)),
    header_policy=HeaderForwardingPolicy(allowed_headers=("X-Request-Id",)),
)
```

`OutboundURLPolicy` blocks insecure HTTP and private/loopback networks by default (`allow_insecure_http=False`, `allow_private_networks=False`). `HeaderForwardingPolicy` prevents leaking inbound cookies and credentials upstream.

### OpenAPI-to-MCP Import

```python
from litestar_mcp import MCP, OpenAPIImportConfig
from litestar_mcp.mcp.openapi_import import import_openapi

openapi_provider = import_openapi(
    "specs/orders-openapi.json",
    base_url="https://orders.example.com",
    allowed_hosts=("orders.example.com",),
    include_tags=("orders",),
    config=OpenAPIImportConfig(),
)

standalone_server = MCP.from_openapi(
    "specs/orders-openapi.json",
    name="Orders MCP",
    base_url="https://orders.example.com",
    allowed_hosts=("orders.example.com",),
)
```

## Multi-Transport Clients and Client OAuth

Connect to Streamable HTTP, stdio subprocess, and legacy SSE remotes through `MCPClientTransport` or aggregate them in a `ClientGroup`:

```python
from litestar_mcp import (
    ClientGroup,
    OAuthClientConfig,
    OAuthClientProvider,
    StdioClientTransport,
    StreamableHTTPTransport,
)
from litestar_mcp.mcp.transports import MemoryOAuthTokenStorage, StdioServerCommandPolicy

oauth_client = OAuthClientProvider(
    OAuthClientConfig(scopes=("mcp:read",)),
    storage=MemoryOAuthTokenStorage(),
)

group = ClientGroup(
    {
        "api": StreamableHTTPTransport("https://api.example.com/mcp", token_provider=oauth_client),
        "local": StdioClientTransport(
            "uv",
            ("run", "litestar", "mcp", "stdio"),
            policy=StdioServerCommandPolicy(allowed_commands=("uv",)),
        ),
    }
)
```

- Use `LitestarStoreOAuthTokenStorage` in multi-worker apps and `MemoryOAuthTokenStorage` in tests or single-process scripts.
- Use `load_mcp_servers_config(path, policy=MCPClientConfigPolicy(...))` and `load_client_group(...)` to load `mcpServers` JSON files with command and URL checks.
- `LegacySSEClientTransport` covers `2024-11-05` SSE servers.

## Developer CLI

`litestar mcp` provides 12 subcommands and `litestar acp` provides 2:

| Command | Purpose |
| --- | --- |
| `litestar mcp list-tools` / `list-resources` / `list-skills` | Inspect registered tools, resources, and `SKILL.md` bundles |
| `litestar mcp run <tool>` | Invoke a registered tool locally |
| `litestar mcp inspect` | Inspect live capabilities, schemas, and metadata |
| `litestar mcp validate` | Run `validate_mcp_readiness` checks |
| `litestar mcp dev` | Start a local development server |
| `litestar mcp install <target>` | Write host config (`claude-code`, `claude-desktop`, `cursor`, `gemini-cli`, `antigravity`; `--dry-run`, `--mode`, `--scope`) |
| `litestar mcp export-tool-spec` | Export tool schemas (`--strict-bounds` checks description limits; omits unused DI params) |
| `litestar mcp export-aistudio` | Generate an AI Studio starter project |
| `litestar mcp stdio` | Serve the app over line-delimited stdio |
| `litestar mcp bridge` | Bridge stdio clients to a Streamable HTTP `/mcp` endpoint |
| `litestar acp stdio` / `litestar acp bridge` | Serve or bridge an ACP agent over stdio or WebSocket |
