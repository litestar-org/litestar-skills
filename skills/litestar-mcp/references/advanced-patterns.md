# Standalone MCP, Skills, A2A, Queued Agents, and Production Patterns

## Standalone MCP App & Stdio Transports

Use `MCP(...)` when the application is primarily an MCP server. Use `LitestarMCP(...)` when adding MCP to an existing Litestar app.

```python
from litestar_mcp import MCP, MCPStdioContext

mcp = MCP("inventory-mcp", instructions="Expose inventory tools.")


@mcp.tool(name="lookup_product", description="Look up a product by SKU.")
def lookup_product(sku: str) -> dict[str, str]:
    """Return product status for the requested SKU."""
    return {"sku": sku, "status": "active"}


@mcp.resource(uri="inventory://status", name="inventory_status")
def inventory_status() -> dict[str, str]:
    """Return inventory service health."""
    return {"status": "healthy"}


@mcp.prompt(name="summarize_product")
def summarize_product(sku: str) -> str:
    """Create a prompt summarizing a product."""
    return f"Summarize product {sku}."


app = mcp.app


if __name__ == "__main__":
    stdio_context = MCPStdioContext(
        client_id="desktop-agent",
        owner_id="alice",
        auth={"sub": "alice", "role": "operator"},
        session={"tenant": "acme"},
        state={"deployment": "production"},
    )
    mcp.run(transport="stdio", stdio_context=stdio_context)
```

`mcp.app` lazily builds the underlying `Litestar` instance; access it after registering standalone decorators. Call `mcp.run(transport="streamable-http", port=8000)` for HTTP (`"stdio"` for line-delimited stdio; `"sse"` is not a valid transport). `@mcp.tool`, `@mcp.resource`, and `@mcp.prompt` accept normal Litestar route-handler kwargs plus `title`, `icons`, `meta` (and `output_schema` on `@mcp.tool`); pass `route_name` when the Litestar handler itself needs a name. Standalone `@mcp.tool()` uses the same JSON-body dispatch path (`_mcp_typed_tool_parameters`) as `LitestarMCP.register_tool()`, preserving nested structs, lists, mappings, explicit `None`, empty lists, reserved parameter names, `type_encoders`, and validation errors.

### Stdio-to-Streamable-HTTP Bridge

Use the bridge when a local MCP client speaks stdio against a running Streamable HTTP endpoint (`httpx2` is included in `litestar-mcp`):

```bash
litestar mcp bridge --endpoint https://api.example.com/mcp --bearer-env MCP_ACCESS_TOKEN
litestar --app app.main:app mcp stdio
```

For programmatic embedding, import `run_stdio_streamable_http_bridge` from `litestar_mcp.mcp.bridge` (or `run_stdio` / `run_stdio_async` from `litestar_mcp.mcp.stdio`). Before sending a new `initialize`, the bridge stops any open session SSE stream, resets negotiated version/session/tool-header state, and omits unnegotiated `MCP-Protocol-Version` and `Mcp-Session-Id` headers so the server negotiates version cleanly. It raises `RuntimeError` if a `2xx` `application/json` response is not a JSON-RPC 2.0 object and suppresses response envelope writes to `stdout` when `request_id` is `None`.

## Skills Over MCP (`MCPSkillsConfig` and `Skill.from_content`)

Configure `MCPConfig(skills=MCPSkillsConfig(...))` to serve `<path>/<name>/SKILL.md` directories over `io.modelcontextprotocol/skills`, or construct in-memory skills from raw `SKILL.md` documents with `Skill.from_content(...)`:

```python
from pathlib import Path

from litestar import Litestar
from litestar_mcp import LitestarMCP, MCPConfig, MCPSkillsConfig, Skill

inline_skill = Skill.from_content(
    "---\nname: triage-playbook\ndescription: Standard triage steps.\n---\n# Playbook\nVerify logs.\n",
    files={"references/checklist.md": "1. Check error rate.\n"},
)

app = Litestar(
    plugins=[
        LitestarMCP(
            MCPConfig(
                name="Skills Server",
                skills=MCPSkillsConfig(
                    paths=[Path("skills")],
                    directory_read=True,
                    max_files_per_skill=512,
                    max_bytes_per_skill=16_777_216,
                    expose_as_prompts=False,
                    list_changed=True,
                ),
            )
        )
    ]
)
```

At startup, `SkillCatalog.from_config` rejects symlinked skill directories, symlinked `SKILL.md` files, and symlinked auxiliary files. Both filesystem parsing and `Skill.from_content` parse YAML frontmatter with `_NoAliasSafeLoader`, rejecting YAML anchors/aliases and verifying SHA-256 digests on `resources/read` (`SkillIntegrityError`). For controller-based skills/prompts, pass `SkillController` / `PromptController` classes or instances to `MCPConfig(skill_controllers=..., prompt_controllers=...)`.

## Tool Execution, `resolved_dependencies`, and `ToolArgumentError`

When invoking a `Tool` outside Litestar's HTTP dispatcher, pass pre-resolved DI services via `resolved_dependencies=...`. Caller `arguments` that collide with injected or DI parameter names raise `ToolArgumentError` (`litestar_mcp.core.tools`):

```python
from typing import Annotated

from litestar_mcp import tool
from litestar_mcp.core.context import ToolContext
from litestar_mcp.core.tools import ToolArgumentError


class Marker:
    __inject_marker__ = True


async def _lookup(item_id: str, db_tag: Annotated[str, Marker()]) -> dict[str, str]:
    return {"item_id": item_id, "db": db_tag}


lookup_tool = tool(name="lookup", description="Look up item.")(_lookup)


async def invoke_lookup() -> dict[str, str]:
    return await lookup_tool.execute(
        {"item_id": "i-1"},
        context=ToolContext(),
        resolved_dependencies={"db_tag": "primary"},
    )
```

## A2A 1.0 Integration (`LitestarA2A` & `agent_to_a2a`)

Install `litestar-mcp[a2a]` to mount `a2a-sdk` JSON-RPC 1.0 and HTTP+JSON REST routes (`/message:send`, `/message:stream`, `/tasks`, `/extendedAgentCard`) alongside `GET /.well-known/agent-card.json`.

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

MCP and A2A routes inherit the application's CSRF policy (neither plugin sets `exclude_from_csrf=True`). Set the configured CSRF opt key explicitly in `route_opt` or `agent_card_route_opt` when an exemption is needed. For custom authentication middleware across Litestar 2.15+ and Litestar 3, subclass `litestar.middleware.ASGIMiddleware` instead of `AbstractAuthenticationMiddleware` + `DefineMiddleware`.

### Tenant- and Owner-Scoped A2A with Per-Run Dishka Scope

Bind `owner_resolver`, `context_builder`, a tenant-aware `TaskStore`, and a per-run Dishka `Scope.REQUEST` container when bridging an `Agent` or `AgentGroup` via `agent_to_a2a(...)`:

```python
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from a2a.server.context import ServerCallContext
from a2a.server.tasks import InMemoryTaskStore
from dishka import AsyncContainer, Scope
from litestar import Litestar, Request
from litestar_mcp.agent import Agent, AgentRuntime, TurnRequest, agent_to_a2a
from litestar_mcp.core.context import ToolContext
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
task_store = InMemoryTaskStore(owner_resolver=resolve_owner)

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
)
app = Litestar(plugins=[a2a_plugin])
```

## Redacted Tool Audit Hooks (`BeforeToolCallHook` / `AfterToolCallHook`)

Wire `before_tool_call` and `after_tool_call` to a `litestar-security` `SecurityEventSink` (`litestar_security.accounts`) logging only argument keys, elapsed duration, and exception class names—never raw parameter values or secrets:

```python
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from litestar import Request
from litestar_mcp import LitestarMCP, MCPConfig
from litestar_security.accounts import SecurityEvent, SecurityEventSink


class AuditLogEventSink(SecurityEventSink):
    """Application-owned SecurityEventSink persisting secret-free tool audit events."""

    def __init__(self) -> None:
        self.events: list[SecurityEvent] = []

    async def emit(self, event: SecurityEvent) -> None:
        self.events.append(event)


audit_sink = AuditLogEventSink()


async def before_tool_audit(tool_name: str, arguments: dict[str, Any], request: Request[Any, Any, Any], /) -> None:
    """Record tool invocation start with redacted argument key names only."""
    await audit_sink.emit(
        SecurityEvent(
            event_id=str(uuid4()),
            occurred_at=datetime.now(timezone.utc),
            operation=f"mcp.tool.start:{tool_name}",
            outcome="started",
            correlation={"arg_keys": ",".join(sorted(arguments)), "path": request.url.path},
        )
    )


async def after_tool_audit(
    tool_name: str,
    arguments: dict[str, Any],
    request: Request[Any, Any, Any],
    /,
    *,
    result: Any,
    exception: Exception | None,
    duration: float,
) -> None:
    """Record completion outcome, duration, and exception type without sensitive payloads."""
    _ = (result, request)
    await audit_sink.emit(
        SecurityEvent(
            event_id=str(uuid4()),
            occurred_at=datetime.now(timezone.utc),
            operation=f"mcp.tool.finish:{tool_name}",
            outcome="error" if exception is not None else "ok",
            correlation={
                "arg_keys": ",".join(sorted(arguments)),
                "duration_ms": f"{duration * 1000:.2f}",
                "error_type": type(exception).__name__ if exception is not None else "",
            },
        )
    )


mcp_plugin = LitestarMCP(
    MCPConfig(
        name="Audited MCP",
        before_tool_call=before_tool_audit,
        after_tool_call=after_tool_audit,
    )
)
```

## Multi-Replica Subscriptions, Queued Agents, Workflows, and Providers

- **Stateless Multi-Replica Subscriptions (`MCPConfig.subscription_channels`)**: Pass a `ChannelsPlugin` (or channels backend) to `MCPConfig(subscription_channels=channels, max_subscriptions_per_session=1024)` so `subscriptions/listen` and resource updates fan out across replicas rather than remaining process-local:

```python
from litestar import Litestar
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar_mcp import LitestarMCP, MCPConfig

channels = ChannelsPlugin(backend=MemoryChannelsBackend(), arbitrary_channels_allowed=True)
app = Litestar(
    plugins=[
        channels,
        LitestarMCP(MCPConfig(subscription_channels=channels, max_subscriptions_per_session=1024)),
    ]
)
```

- **Queued Agent Chat & Turn Channels (`litestar_mcp.queues`)**:
  - `QueuedAgentChatController` sets `allow_client_dynamic_context = False` so callers cannot overwrite server-side dynamic context via JSON request bodies. `enqueue_turn()` reuses `ToolContext._resolve_user_id()` (including `user_id`, rejecting `bool`) to match `stream_turn()` owner-channel resolution.
  - `agent_turn_channel(turn_id, owner=owner_id)` isolates turn streams per owner (`litestar_mcp:agent:<owner>:<turn_id>`).
  - `emit_agent_frame(channels, turn_id, frame, owner=owner_id)` prefers `channels.wait_published(...)` so short-lived queue jobs flush frames before returning.
  - `QueueTaskExecutor(principal_loader=...)` fails closed when `owner_id` is non-None and `principal_loader` raises or returns `None`. When `QueuePlugin` defines `task_dependency_provider`, implicit `MCPConfig(tasks=None)` disables MCP tasks with a warning, and explicit `tasks=True` / `MCPTaskConfig()` raises `ImproperlyConfiguredException` (pass `tasks=False` or `tasks=MCPTaskConfig(executor="in_process")`).
  - `DurableWorkflowEngine(workflows, store_ttl_seconds=86_400)` bounds run and node record lifetimes in the Litestar `Store`.
- **Streaming `httpx2` Model Providers (`litestar_mcp.agent.providers`)**: Lazily exports `AnthropicProvider`, `OpenAIProvider`, `AzureOpenAIProvider`, `OpenRouterProvider`, `BedrockProvider`, `OllamaProvider`, and `OpenAICompatibleProvider` along with `ProviderTransport`, `ProviderDialect`, `ProviderHTTPError`, `ProviderStreamError`, and `WireHistoryMemo`, sharing an optional `client: httpx2.AsyncClient | None`. `ProviderTransport` accepts `timeout: httpx2.Timeout | float | None = None` and defaults internally created clients to `httpx2.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)`. `BedrockProvider` restricts ambient AWS credential lookup to official region-matched `bedrock-runtime` / `bedrock-runtime-fips` HTTPS endpoints, rejects empty `api_key=""` and empty `call_id`s, and marks error tool results with `status: "error"`. `AnthropicProvider`, `OpenAIProvider`, and `BedrockProvider` reject duplicate `call_id`s, and usage merging ignores explicit `null` delta fields.

## Protected Interactive State & Tool Confirmation

Configure `MCPConfig(tool_request_state=MCPRequestStateConfig(...))` when tools return `MCPInputRequiredResult` or call `confirm_tool_call(message, confirmation_id=...)`. The server stores continuation state and returns an opaque handle bound to the authenticated owner, tool name, and canonicalized arguments (normalizing finite integer-valued floats, keeping `bool` distinct from `int`, rejecting non-finite floats). Successful retries redeem the handle atomically before dispatch or task admission.

- **Single-process default**: `MCPRequestStateConfig(ttl_seconds=300, max_pending=1024)` uses an in-memory store scoped per `MCPConfig` instance.
- **Multi-worker Redis**: Pass `store=RedisRequestStateStore(redis_client)` (async Redis 6.2+ implementing `set(..., ex=..., nx=True)` and `getdel(...)`), a stable `secret: bytes` of at least 32 bytes, and a non-blank `namespace`.
- **Custom caller scoping**: Pass `owner_key=lambda ctx: ...` when subject IDs collide across issuers or tenants; on stdio, set a trusted `MCPStdioContext.owner_id`.
- **Read-only client metadata**: `MCPRequestContext.meta` exposes a frozen (`MappingProxyType` / `tuple`) snapshot of `params._meta` on `tools/call` (inline calls and in-process tasks; `None` on `QueueTaskExecutor` workers). Treat values in `meta` as untrusted client input.
- **Scope boundary**: Prompt/resource continuations and tool continuations with `tool_request_state=None` expose raw client `requestState`. `confirm_tool_call` requires client `elicitation` capability and marks `ToolTaskCall.confirmed_action` only for the admitted initial attempt (`attempt == 1`).

```python
from typing import Any

from litestar import post
from litestar_mcp import (
    MCPConfig,
    MCPInputRequiredResult,
    MCPRequestStateConfig,
    RedisRequestStateStore,
    confirm_tool_call,
    mcp_tool,
)


def build_state_config(redis_client: Any, signing_key: bytes) -> MCPConfig:
    """Enable shared single-use tool continuations across application workers."""
    return MCPConfig(
        tasks=True,
        tool_request_state=MCPRequestStateConfig(
            ttl_seconds=300,
            store=RedisRequestStateStore(redis_client),
            secret=signing_key,
            namespace="billing-api",
        ),
    )


@mcp_tool(task_support="required", task_input_before_start=True)
@post("/reports/publish")
async def publish_report() -> MCPInputRequiredResult | dict[str, str]:
    """Require explicit user confirmation before publishing a report."""
    if challenge := confirm_tool_call("Publish this report?", confirmation_id="publish-report"):
        return challenge
    return {"status": "published"}
```

## Binary Resources, Multi-Round-Trip Inputs, and Authentication (`litestar-security`)

Return `MCPResourceLink` when a stable resource URI can be fetched later, `MCPBlobResource` only when binary must be embedded immediately, and `MCPInputRequiredResult` for multi-round-trip confirmation (`ctx.input_responses`):

```python
from litestar import Litestar, Response, get, post
from litestar_mcp import (
    LitestarMCP,
    MCPConfig,
    MCPInputRequiredResult,
    MCPRequestContext,
    MCPResourceLink,
    get_mcp_request_context,
)
from litestar_security import SecurityConfig, SecurityPlugin, required
from litestar_security.providers.oauth import ProtectedResourceConfig


@get("/reports/latest-link", mcp_tool="generate_report")
async def generate_report() -> MCPResourceLink:
    """Provide a linked resource pointing to the generated report."""
    return MCPResourceLink(name="report.pdf", uri="litestar://latest_report", mime_type="application/pdf", size=4)


@get("/reports/latest", mcp_resource="latest_report", mcp_resource_mime_type="application/pdf")
async def latest_report() -> Response[bytes]:
    """Stream binary content for the latest report."""
    return Response(content=b"%PDF", media_type="application/pdf")


@post("/deploy", mcp_tool="deploy_service")
async def deploy_service(environment: str) -> MCPInputRequiredResult | dict[str, str]:
    """Deploy service with confirmation on production."""
    ctx: MCPRequestContext = get_mcp_request_context()
    if environment == "production" and (not ctx.input_responses or "confirm" not in ctx.input_responses):
        return MCPInputRequiredResult(
            input_requests={"confirm": {"type": "boolean", "description": "Confirm production deployment"}},
            request_state="awaiting_confirmation",
        )
    return {"status": "deployed", "environment": environment}


security_config = SecurityConfig(
    protected_resource=ProtectedResourceConfig(
        resource="https://api.example.com/mcp",
        authorization_servers=("https://company.okta.com",),
        scopes_supported=("mcp:read", "mcp:write"),
    ),
)

app = Litestar(
    route_handlers=[generate_report, latest_report, deploy_service],
    plugins=[
        SecurityPlugin(security_config),
        LitestarMCP(MCPConfig(name="Protected MCP API", auth=required("oidc"))),
    ],
)
```

## Description Bounds & Extra `MCPConfig` Options

`validate_tool_descriptions(...)` (`litestar_mcp.utils`) and `litestar mcp export-tool-spec --strict-bounds` enforce `max_tool_description_length`, `max_param_description_length`, and `max_output_field_description_length` recursively across `$defs`, `definitions`, `properties`, `items`, `prefixItems`, `additionalProperties`, `anyOf`, `oneOf`, and `allOf` branches (keeping root schema summaries exempt). `MCPConfig` also accepts `opt_keys` (`MCPOptKeys()`), `infer_http_method_annotations=True`, `ui_mime_types=None`, and `filter_app_only_tools=False`.
