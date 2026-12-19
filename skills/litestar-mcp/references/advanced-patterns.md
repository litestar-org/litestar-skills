# Standalone MCP, Skills, Completions, Elicitation, State, and Production Patterns

## Standalone MCP App & Stdio Transports

Use `MCP(...)` when the application is primarily an MCP server. Use `LitestarMCP(...)` when adding MCP to an existing Litestar app. Both support `mount(...)`, `add_provider(...)`, `add_transform(...)`, and completion registration (`@mcp.completion(...)` / `register_completion(...)`); `MCP.from_openapi(...)` builds a standalone server directly from an OpenAPI spec.

```python
from litestar_mcp import CompletionResult, MCP, MCPStdioContext

mcp = MCP("inventory-mcp", instructions="Expose inventory tools.")


@mcp.tool(name="lookup_product", description="Look up a product by SKU.", version="1.0.0")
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


@mcp.completion(prompt="summarize_product", argument="sku")
def complete_sku(value: str) -> CompletionResult:
    """Autocomplete product SKU prefixes."""
    candidates = [sku for sku in ("SKU-100", "SKU-200") if sku.startswith(value)]
    return CompletionResult(values=candidates)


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

`mcp.app` lazily builds the underlying `Litestar` instance; access it after registering standalone decorators. Call `mcp.run(transport="streamable-http", port=8000)` for HTTP (`"stdio"` for line-delimited stdio; `"sse"` is not a valid transport). `@mcp.tool`, `@mcp.resource`, and `@mcp.prompt` accept normal Litestar route-handler kwargs plus `title`, `icons`, `meta`, and `version` (and `output_schema` on `@mcp.tool`); pass `route_name` when the Litestar handler itself needs a name. Standalone `@mcp.tool()` uses the same JSON-body dispatch path as `LitestarMCP.register_tool()`, preserving nested structs, lists, mappings, explicit `None`, empty lists, reserved parameter names, `type_encoders`, and validation errors.

### Stdio-to-Streamable-HTTP Bridge

Use the bridge when a local MCP client speaks stdio against a running Streamable HTTP endpoint (`httpx2` is included in `litestar-mcp`):

```bash
litestar mcp bridge --endpoint https://api.example.com/mcp --bearer-env MCP_ACCESS_TOKEN
litestar --app app.main:app mcp stdio
```

For programmatic embedding, import `run_stdio_streamable_http_bridge` from `litestar_mcp.mcp.bridge` (or `run_stdio` / `run_stdio_async` from `litestar_mcp.mcp.stdio`). Before sending a new `initialize`, the bridge stops any open session SSE stream, resets negotiated version/session/tool-header state, and omits unnegotiated `MCP-Protocol-Version` and `Mcp-Session-Id` headers so the server negotiates version cleanly. It raises `RuntimeError` if a `2xx` `application/json` response is not a JSON-RPC 2.0 object and suppresses response envelope writes to `stdout` when `request_id` is `None`.

## Skills Over MCP (`MCPSkillsConfig`, `Skill.from_content`, and `load_skill_from_markdown`)

Configure `MCPConfig(skills=MCPSkillsConfig(...))` to serve `<path>/<name>/SKILL.md` directories over `io.modelcontextprotocol/skills`, exclude specific skills via `exclude_skills=frozenset({"draft-skill"})`, or load individual `SKILL.md` files directly with `Skill.from_content(...)` / `load_skill_from_markdown(...)`:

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
                    exclude_skills=frozenset({"internal-only"}),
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

At startup, `SkillCatalog.from_config` rejects symlinked skill directories, symlinked `SKILL.md` files, and symlinked auxiliary files. Both filesystem parsing and `Skill.from_content` reject YAML anchors/aliases and verify SHA-256 digests on `resources/read` (`SkillIntegrityError`). For controller-based skills/prompts, pass `SkillController` / `PromptController` classes or instances to `MCPConfig(skill_controllers=..., prompt_controllers=...)`.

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

## Declarative Elicitation (`Elicit` / `Resolve`) & Protected Tool State

Configure `MCPConfig(tool_request_state=MCPRequestStateConfig(...))` when tools return `MCPInputRequiredResult`, call `confirm_tool_call(message, confirmation_id=...)`, or annotate parameters with `Elicit(...)` / `Resolve(...)`. The server stores continuation state and returns an opaque handle bound to the authenticated owner, tool name, and canonicalized arguments (normalizing finite integer-valued floats, keeping `bool` distinct from `int`, rejecting non-finite floats). Successful retries redeem the handle atomically before dispatch or task admission.

- **Single-process default**: `MCPRequestStateConfig(ttl_seconds=300, max_pending=1024)` uses an in-memory store scoped per `MCPConfig` instance.
- **Multi-worker Redis**: Pass `store=RedisRequestStateStore(redis_client)` (async Redis 6.2+ implementing `set(..., ex=..., nx=True)` and `getdel(...)`), a stable `secret: bytes` of at least 32 bytes, and a non-blank `namespace`.
- **Custom caller scoping**: Pass `owner_key=lambda ctx: ...` when subject IDs collide across issuers or tenants; on stdio, set a trusted `MCPStdioContext.owner_id`.
- **Read-only client metadata**: `MCPRequestContext.meta` exposes a frozen (`MappingProxyType` / `tuple`) snapshot of `params._meta` on `tools/call` (inline calls and in-process tasks; `None` on `QueueTaskExecutor` workers). Treat values in `meta` as untrusted client input.

```python
from typing import Annotated, Any

import msgspec
from litestar import post
from litestar_mcp import (
    Elicit,
    MCPConfig,
    MCPInputRequiredResult,
    MCPRequestStateConfig,
    RedisRequestStateStore,
    confirm_tool_call,
    mcp_tool,
)


class ReleaseApproval(msgspec.Struct):
    """Structured form elicitation response."""

    ticket: str
    approved: bool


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


@post("/releases/promote", mcp_tool="promote_release")
async def promote_release(
    approval: Annotated[ReleaseApproval, Elicit("Approve release promotion")],
) -> dict[str, str | bool]:
    """Collect typed approval input via declarative elicitation."""
    return {"ticket": approval.ticket, "approved": approval.approved}
```

## Redacted Tool Audit Hooks (`BeforeToolCallHook` / `AfterToolCallHook`)

Wire `before_tool_call` and `after_tool_call` to a `litestar-security` `SecurityEventSink` (`litestar_security.accounts`) logging only argument keys, elapsed duration, and exception class names, never raw parameter values or secrets:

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

## Multi-Replica Subscriptions, Binary Resources, & `litestar-security`

Pass a `ChannelsPlugin` (or channels backend) to `MCPConfig(subscription_channels=channels, max_subscriptions_per_session=1024)` so `subscriptions/listen` and resource updates fan out across replicas via `SubscriptionManager` (`MCP_SUBSCRIPTION_BROKER_CHANNEL`).

Return `MCPResourceLink` when a stable resource URI can be fetched later, `MCPBlobResource` only when binary must be embedded immediately, and delegate route auth + RFC 9728 metadata to `litestar-security` when sharing auth with the rest of your Litestar app (or use built-in `OAuthAuthConfig` from [oauth-and-middleware.md](oauth-and-middleware.md)):

```python
from litestar import Litestar, Response, get
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar_mcp import LitestarMCP, MCPConfig, MCPResourceLink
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


channels = ChannelsPlugin(backend=MemoryChannelsBackend(), arbitrary_channels_allowed=True)
security_config = SecurityConfig(
    protected_resource=ProtectedResourceConfig(
        resource="https://api.example.com/mcp",
        authorization_servers=("https://company.okta.com",),
        scopes_supported=("mcp:read", "mcp:write"),
    ),
)

app = Litestar(
    route_handlers=[generate_report, latest_report],
    plugins=[
        channels,
        SecurityPlugin(security_config),
        LitestarMCP(
            MCPConfig(
                name="Protected MCP API",
                auth=required("oidc"),
                subscription_channels=channels,
            )
        ),
    ],
)
```

## Description Bounds & Extra `MCPConfig` Options

`validate_tool_descriptions(...)` (`litestar_mcp.utils`) and `litestar mcp export-tool-spec --strict-bounds` enforce `max_tool_description_length`, `max_param_description_length`, and `max_output_field_description_length` recursively across `$defs`, `definitions`, `properties`, `items`, `prefixItems`, `additionalProperties`, `anyOf`, `oneOf`, and `allOf` branches (keeping root schema summaries exempt). `MCPConfig` also accepts `opt_keys` (`MCPOptKeys()`), `infer_http_method_annotations=True`, `ui_mime_types=None`, and `filter_app_only_tools=False`.

For A2A 1.0 and ACP integrations, see [acp-and-a2a.md](acp-and-a2a.md). For agents, providers, classifiers, hooks, and durable workflows, see [agents-workflows-and-providers.md](agents-workflows-and-providers.md).
