# ACP and A2A 1.0 Protocol Integrations

## Agent Client Protocol (`litestar_mcp.acp`)

Install `litestar-mcp[acp]` (`websockets>=15.0`) to expose an `Agent`, `AgentGroup`, or `AgentRuntime` over ACP (`ACP_PROTOCOL_VERSION = 1`) via WebSocket, HTTP, or stdio, or proxy an upstream ACP subprocess/connection.

### Mounting `LitestarACP` / `agent_to_acp`

```python
from litestar import Litestar
from litestar_mcp.acp import ACPConfig, ACPMCPServerPolicy, LitestarACP
from litestar_mcp.agent import Agent, MockModelClient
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

Key `litestar_mcp.acp` and `litestar_mcp.agent.bridges.acp` surfaces:

| Surface | Purpose |
| --- | --- |
| `LitestarACP` / `agent_to_acp` | Mounts ACP WebSocket + optional HTTP transport (`enable_http_transport`) on a Litestar app |
| `ACPConfig` | Controls `path`, `allowed_hosts`, `allowed_origins`, `max_message_bytes`, `max_pending_requests`, `client_rpc_timeout`, `session_ttl_seconds`, `allow_persistent_approvals`, `mcp_server_policy`, `guards`, `auth`, `route_opt` |
| `ACPMCPServerPolicy` | Restricts client-injected MCP servers (`stdio`, URL, host allowlists) during ACP sessions |
| `ACPProxyConfig` / `create_acp_proxy_controller` | Proxies WebSocket clients to an upstream `ACPConnection` with optional `mcp_server_injector` and `allow_client_mcp_servers=False` default |
| `ACPClient` / `ACPConnection` / `ACPService` | Programmatic client and server connection layers (`ACPSessionIndex`, `ACPSessionMetadata`) |
| `WorkspaceFilesystemHandler` / `SubprocessTerminalHandler` | Host filesystem and terminal capability handlers for ACP clients |
| `run_acp_stdio` / `run_acp_bridge` / `run_acp_ws_bridge` | Stdio server and WebSocket/HTTP bridges (`litestar acp stdio`, `litestar acp bridge`, `ACPStdioContext`) |
| `acp_to_tools` / `acp_to_a2a` | Wrap a remote `ACPClient` as agent `Tool`s or bridge it onto A2A 1.0 |

## A2A 1.0 Integration (`litestar_mcp.a2a`, `LitestarA2A`, `agent_to_a2a`)

Install `litestar-mcp[a2a]` (`a2a-sdk>=1.4.1`) to mount A2A 1.0 JSON-RPC and HTTP+JSON REST routes (`/message:send`, `/message:stream`, `/tasks`, `/extendedAgentCard`) alongside `GET /.well-known/agent-card.json`.

| `A2AConfig` Option | Type | Default | Description |
| --- | --- | --- | --- |
| `path` | `str` | `"/a2a"` | Mount path of the A2A JSON-RPC route |
| `agent_card_path` | `str` | `"/.well-known/agent-card.json"` | Mount path of the public agent card route |
| `guards` | `Sequence[Guard]` | `()` | Litestar guards applied to the JSON-RPC route |
| `auth` | `Any \| None` | `None` | Route authentication policy merged into RPC handler `opt["auth"]` |
| `route_opt` | `dict[str, Any]` | `{}` | Extra `opt` entries merged into A2A transport routes |
| `agent_card_route_opt` | `dict[str, Any]` | `{}` | Extra `opt` entries for `agent_card_path` (only `exclude_from_auth` defaults `True`) |
| `context_builder` | `Callable \| None` | `None` | `(request, ServerCallContext)` callback to authorize tenants or enrich context |
| `tenant_header` | `str \| None` | `"X-A2A-Tenant"` | Header supplying tenant identifier (`None` disables header lookup) |
| `enable_http_json` | `bool` | `True` | Mount A2A HTTP+JSON REST endpoints alongside `POST /a2a` |
| `include_in_schema` | `bool` | `False` | Include `/a2a` and `/.well-known/agent-card.json` in OpenAPI |
| `agent_card_max_age` | `int` | `300` | `Cache-Control` `max-age` in seconds for the agent card |
| `stream_cleanup_timeout` | `float` | `5.0` | Positive finite seconds allowed for stream producer cleanup |
| `a2ui` | `A2AA2UIConfig \| bool \| None` | `None` | Enable A2UI v1.0 extension negotiation and data-part encoding |
| `file_uri_policy` | `FileUriPolicy \| None` | `None` | Restrict outbound/inbound file URIs on A2A file parts (`FileUriPolicyError`) |
| `max_tasks` / `task_ttl_seconds` | `int \| None` / `float \| None` | defaults | Capacity and TTL bounds for `BoundedInMemoryTaskStore` |

MCP, ACP, and A2A routes inherit the application's CSRF policy (no plugin sets `exclude_from_csrf=True`). Set the configured CSRF opt key explicitly in `route_opt` or `agent_card_route_opt` when an exemption is intended. For custom authentication middleware across Litestar 2.15+ and Litestar 3, subclass `litestar.middleware.ASGIMiddleware`.

### Tenant- and Owner-Scoped A2A with `BoundedInMemoryTaskStore` and Per-Run Dishka Scope

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from a2a.server.context import ServerCallContext
from dishka import AsyncContainer, Scope
from litestar import Litestar, Request
from litestar_mcp.a2a import BoundedInMemoryTaskStore, FileUriPolicy
from litestar_mcp.agent import Agent, AgentRuntime, agent_to_a2a
from litestar_security import required


def resolve_owner(call_context: ServerCallContext) -> str:
    """Derive composite tenant:user owner key from ServerCallContext."""
    tenant = str(call_context.state.get("tenant_id", "default"))
    user_name = getattr(call_context.user, "user_name", "anonymous")
    return f"{tenant}:{user_name}"


async def authorize_a2a_context(request: Request[Any, Any, Any], call_context: ServerCallContext) -> ServerCallContext:
    """Bind verified tenant state onto the A2A ServerCallContext."""
    tenant_id = request.headers.get("X-A2A-Tenant") or "default"
    call_context.state["tenant_id"] = tenant_id
    return call_context


@asynccontextmanager
async def open_run_container(root_container: AsyncContainer) -> AsyncIterator[AsyncContainer]:
    """Open an isolated Scope.REQUEST Dishka container for a single agent run."""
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
)
app = Litestar(plugins=[a2a_plugin])
```
