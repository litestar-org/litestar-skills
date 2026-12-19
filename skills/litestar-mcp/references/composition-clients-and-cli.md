# Server Composition, Transforms, CodeMode, Proxy, OpenAPI Import, Clients, and CLI

## Providers and Transforms (`litestar_mcp.mcp.providers`, `litestar_mcp.mcp.transforms`)

Compose multiple MCP servers, upstream proxies, and OpenAPI catalogs onto a single `LitestarMCP` or standalone `MCP` server using `providers` and `transforms`:

- **Providers**: `LocalProvider` (in-memory tools/resources/prompts), `MountedServerProvider` (created by `plugin.mount(other, namespace="billing")` or `mcp.mount(...)`), `ProxyProvider` (remote MCP server via `create_proxy(...)`), `OpenAPIProvider` (REST API via `import_openapi(...)`), and `ScopedProvider` (wraps a provider with local transforms).
- **Transforms**: `Namespace("prefix")` (prefixes names/URIs), `ToolTransform` (rename/reword/wrap a tool), `Visibility` (predicate-gated exposure), `VersionFilter` (filters primitives by `version=` metadata), and `CodeMode` (replaces large catalogs with search/schema/sandboxed execution tools).

Attach via `MCPConfig(providers=[...], transforms=[...])` or imperatively via `plugin.add_provider(...)`, `plugin.add_transform(...)`, and `plugin.mount(...)` (same methods exist on `MCP`).

```python
from litestar_mcp import (
    CodeMode,
    CodeModeConfig,
    LitestarMCP,
    MCP,
    MCPConfig,
    Namespace,
    VersionFilter,
)

sub_mcp = MCP("billing")


@sub_mcp.tool(name="get_invoice", version="2.0.0")
def get_invoice(invoice_id: str) -> dict[str, str]:
    """Fetch a billing invoice by ID."""
    return {"invoice_id": invoice_id, "status": "paid"}


root_plugin = LitestarMCP(
    MCPConfig(
        name="Gateway MCP",
        transforms=[VersionFilter(min_version="2.0.0")],
    )
)
root_plugin.mount(sub_mcp, namespace="billing", transforms=[Namespace("v2")])
```

### CodeMode (`litestar_mcp.mcp.codemode`)

`CodeMode(CodeModeConfig(...))` collapses large tool catalogs behind three meta-tools (`search_tools`, `get_tool_schema`, `execute_code`) with AST-bounded execution (`max_code_bytes=8192`, `max_ast_nodes=200`, `max_ast_depth=32`, `max_tool_calls=16`, `max_loop_iterations=1000`, `timeout_seconds=10.0`). Set `enable_execute=False` for discovery-only mode or `passthrough_tools=("health_check",)` to keep selected tools directly callable.

## Upstream Proxy and OpenAPI Import

### Remote MCP Proxy (`create_proxy`)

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

`OutboundURLPolicy` blocks insecure HTTP and private/link-local/loopback networks by default (`allow_insecure_http=False`, `allow_private_networks=False`). `HeaderForwardingPolicy` restricts forwarded inbound headers so credentials and cookies are never leaked upstream accidentally.

### OpenAPI-to-MCP Import (`import_openapi`, `MCP.from_openapi`)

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

## Multi-Transport Clients and Client OAuth (`litestar_mcp.mcp.transports`)

Connect to Streamable HTTP, stdio subprocess, and legacy SSE MCP servers through a unified `MCPClientTransport` interface or aggregate multiple servers in a `ClientGroup`:

```python
from litestar_mcp import (
    ClientGroup,
    OAuthClientConfig,
    OAuthClientProvider,
    StdioClientTransport,
    StreamableHTTPTransport,
    load_client_group,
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

- Use `LitestarStoreOAuthTokenStorage` in multi-worker apps; use `MemoryOAuthTokenStorage` for tests or single-process CLI scripts.
- Use `load_mcp_servers_config(path, policy=MCPClientConfigPolicy(...))` and `load_client_group(...)` to load standard `mcpServers` JSON configurations with command and URL policy checks.
- `LegacySSEClientTransport` supports legacy `2024-11-05` SSE servers when interoperating with older remotes.

## Developer CLI (`litestar mcp` & `litestar acp`)

`litestar mcp` provides 12 subcommands and `litestar acp` provides 2 subcommands:

| Command | Purpose |
| --- | --- |
| `litestar mcp list-tools` / `list-resources` / `list-skills` | Inspect registered tools, resources, and `SKILL.md` bundles |
| `litestar mcp run <tool>` | Invoke a registered tool locally from the terminal |
| `litestar mcp inspect` | Inspect live server capabilities, schemas, and metadata |
| `litestar mcp validate` | Run `validate_mcp_readiness` checks (schemas, bounds, annotations, OAuth) |
| `litestar mcp dev` | Start a local development server for rapid iteration |
| `litestar mcp install <target>` | Write host MCP config (`claude-code`, `claude-desktop`, `cursor`, `gemini-cli`, `antigravity`; supports `--dry-run`, `--mode`, `--scope`) |
| `litestar mcp export-tool-spec` | Export tool schemas (`--strict-bounds` enforces description length limits) |
| `litestar mcp export-aistudio` | Generate an AI Studio starter project for the app's MCP/A2UI surfaces |
| `litestar mcp stdio` | Serve the Litestar app directly over line-delimited stdio |
| `litestar mcp bridge` | Bridge local stdio clients to a remote Streamable HTTP `/mcp` endpoint |
| `litestar acp stdio` / `litestar acp bridge` | Serve or bridge an ACP agent over stdio or WebSocket |
