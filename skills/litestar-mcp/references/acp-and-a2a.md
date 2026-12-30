# ACP and A2A Protocol Integrations

Contents:

- [Agent Client Protocol (ACP)](#agent-client-protocol-acp)
- [A2A 0.3 and 1.0 Integration](#a2a-03-and-10-integration)
- [Tenant-Scoped A2A and OpenTelemetry](#tenant-scoped-a2a-and-opentelemetry)

## Agent Client Protocol (ACP)

Install `litestar-mcp[acp]` (`websockets>=15.0`) to expose an `Agent`, `AgentGroup`, or `AgentRuntime` over ACP (`ACP_PROTOCOL_VERSION = 1`) via WebSocket, optional HTTP, or stdio, or proxy an upstream ACP subprocess/connection.

```python
from litestar import Litestar
from litestar_mcp.acp import ACPConfig, ACPMCPServerPolicy
from litestar_mcp.agent import Agent
from litestar_mcp.agent.bridges.acp import agent_to_acp

coding_agent = Agent(name="coder", instructions="Help edit and review workspace code.")
acp_plugin = agent_to_acp(
    coding_agent,
    path="/acp",
    config=ACPConfig(
        name="workspace-coder",
        allowed_hosts=("127.0.0.1:*",),
        allowed_origins=("http://127.0.0.1:3000",),
        mcp_server_policy=ACPMCPServerPolicy(allow_stdio=False),
    ),
)
app = Litestar(plugins=[acp_plugin])
```

| Surface (`litestar_mcp.acp` / `litestar_mcp.agent.bridges.acp`) | Purpose |
| --- | --- |
| `LitestarACP` / `agent_to_acp` | Mounts ACP WebSocket and optional HTTP transport (`enable_http_transport`) |
| `ACPConfig` | `path`, `allowed_hosts`, `allowed_origins`, message/pending/TTL limits, `mcp_server_policy`, `guards`, `auth`, `route_opt` |
| `ACPMCPServerPolicy` | Restricts client-injected MCP servers (`stdio`, URL, host allowlists) |
| `ACPProxyConfig` / `create_acp_proxy_controller` | Proxies WebSocket clients to an upstream `ACPConnection` (`allow_client_mcp_servers=False` default) |
| `ACPClient` / `ACPConnection` / `ACPService` | Programmatic client and server connection layers |
| `WorkspaceFilesystemHandler` / `SubprocessTerminalHandler` | Host filesystem and terminal handlers |
| `run_acp_stdio` / `run_acp_bridge` / `run_acp_ws_bridge` | Stdio server and WebSocket/HTTP bridges (`ACPStdioContext`) |
| `acp_to_tools` / `acp_to_a2a` | Wrap a remote `ACPClient` as `Tool`s or bridge it onto A2A (accepts `telemetry=`) |

## A2A 0.3 and 1.0 Integration

Install `litestar-mcp[a2a]` (`a2a-sdk>=1.4.1`). `LitestarA2A` serves both A2A 0.3 and A2A 1.0 from the same URLs over JSON-RPC and HTTP+JSON without extra configuration:

- Requests without an `A2A-Version` header are treated as A2A 0.3 per spec.
- The public agent card adds 0.3 fields while retaining 1.0 interfaces and valid card signatures.
- `A2AConfig.context_builder` receives 1.0 method names for both protocol versions.
- Outbound `a2a_to_tools(...)` no longer forces `A2A-Version: 1.0`, letting the SDK send the version of the remote card's selected interface.

| `A2AConfig` Option | Default | Description |
| --- | --- | --- |
| `path` | `"/a2a"` | Mount path for JSON-RPC and HTTP+JSON endpoints |
| `agent_card_path` | `"/.well-known/agent-card.json"` | Public agent card path |
| `guards` / `auth` | `()` / `None` | Litestar guards and auth policy merged into RPC handler `opt` |
| `route_opt` / `agent_card_route_opt` | `{}` / `{}` | Extra `opt` entries (`agent_card_path` defaults `exclude_from_auth=True`) |
| `context_builder` | `None` | `(request, ServerCallContext)` callback receiving 1.0 method names |
| `tenant_header` | `"X-A2A-Tenant"` | Tenant header (`None` disables header lookup) |
| `enable_http_json` | `True` | Mount HTTP+JSON REST routes alongside `POST /a2a` |
| `include_in_schema` | `False` | Expose A2A routes in OpenAPI |
| `agent_card_max_age` | `300` | `Cache-Control` `max-age` seconds for the agent card |
| `stream_cleanup_timeout` | `5.0` | Positive finite cleanup timeout for stream producers |
| `a2ui` | `None` | `A2AA2UIConfig \| bool \| None` for A2UI v1.0 negotiation |
| `file_uri_policy` | `None` | `FileUriPolicy` restricting A2A file-part URIs (`FileUriPolicyError`) |
| `max_tasks` / `task_ttl_seconds` | defaults | Bounds for `BoundedInMemoryTaskStore` |
| `telemetry` | `None` | `TelemetryConfig` enabling OpenTelemetry spans on A2A requests |

MCP, ACP, and A2A routes inherit Litestar's CSRF policy (none force `exclude_from_csrf=True`). Set the configured CSRF opt key explicitly in `route_opt` or `agent_card_route_opt` only when an exemption is intended. For custom auth middleware across Litestar 2.15+ and 3, subclass `litestar.middleware.ASGIMiddleware`.

## Tenant-Scoped A2A and OpenTelemetry

Pass `TelemetryConfig(enable_spans=True)` via `A2AConfig.telemetry`, `agent_to_a2a(..., telemetry=...)`, or `acp_to_a2a(..., telemetry=...)`. If constructing an SDK request handler manually, pass `plugins=build_a2a_plugins(telemetry)` (from `litestar_mcp.a2a`), which preserves plugins registered via `a2a.plugins.set_global` and returns `None` when tracing is off, OpenTelemetry is absent, or global plugins already trace A2A requests.

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from a2a.server.context import ServerCallContext
from dishka import AsyncContainer, Scope
from litestar import Litestar, Request
from litestar_mcp.a2a import BoundedInMemoryTaskStore, FileUriPolicy
from litestar_mcp.agent import Agent, AgentRuntime, agent_to_a2a
from litestar_mcp.core.observability import TelemetryConfig
from litestar_security import required


def resolve_owner(call_context: ServerCallContext) -> str:
    tenant = str(call_context.state.get("tenant_id", "default"))
    user_name = getattr(call_context.user, "user_name", "anonymous")
    return f"{tenant}:{user_name}"


async def authorize_a2a_context(request: Request[Any, Any, Any], call_context: ServerCallContext) -> ServerCallContext:
    call_context.state["tenant_id"] = request.headers.get("X-A2A-Tenant") or "default"
    return call_context


@asynccontextmanager
async def open_run_container(root_container: AsyncContainer) -> AsyncIterator[AsyncContainer]:
    async with root_container(scope=Scope.REQUEST) as run_container:
        yield run_container


support_agent = Agent(name="support_agent", instructions="Resolve customer inquiries.")
task_store = BoundedInMemoryTaskStore(max_tasks=1000, ttl_seconds=3600.0, owner_resolver=resolve_owner)

a2a_plugin = agent_to_a2a(
    support_agent,
    path="/a2a",
    base_url="https://api.example.com",
    runtime=AgentRuntime(support_agent),
    task_store=task_store,
    owner_resolver=resolve_owner,
    context_builder=authorize_a2a_context,
    auth=required("oidc"),
    tenant_header="X-A2A-Tenant",
    enable_http_json=True,
    file_uri_policy=FileUriPolicy(allowed_hosts=("files.example.com",)),
    telemetry=TelemetryConfig(enable_spans=True),
)
app = Litestar(plugins=[a2a_plugin])
```
