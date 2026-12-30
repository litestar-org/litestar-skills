# Standalone MCP, Skills, State, Audit Hooks, and Subscriptions

Contents:

- [Standalone MCP and Stdio Bridge](#standalone-mcp-and-stdio-bridge)
- [Skills Over MCP](#skills-over-mcp)
- [Tool Execution and DI Errors](#tool-execution-and-di-errors)
- [Elicitation and Protected Tool State](#elicitation-and-protected-tool-state)
- [Redacted Tool Audit Hooks](#redacted-tool-audit-hooks)
- [Subscriptions, Binary Links, and Security](#subscriptions-binary-links-and-security)
- [Description Bounds and Extra Options](#description-bounds-and-extra-options)

## Standalone MCP and Stdio Bridge

Use `MCP(...)` when the app is primarily an MCP server and `LitestarMCP(...)` when adding MCP to an existing app. Both support `mount(...)`, `add_provider(...)`, `add_transform(...)`, and `@mcp.completion(...)`; `MCP.from_openapi(...)` builds from an OpenAPI spec.

```python
from litestar_mcp import CompletionResult, MCP, MCPStdioContext

mcp = MCP("inventory-mcp", instructions="Expose inventory tools.")


@mcp.tool(name="lookup_product", description="Look up a product by SKU.", version="1.0.0")
def lookup_product(sku: str) -> dict[str, str]:
    return {"sku": sku, "status": "active"}


@mcp.resource(uri="inventory://status", name="inventory_status")
def inventory_status() -> dict[str, str]:
    return {"status": "healthy"}


@mcp.prompt(name="summarize_product")
def summarize_product(sku: str) -> str:
    return f"Summarize product {sku}."


@mcp.completion(prompt="summarize_product", argument="sku")
def complete_sku(value: str) -> CompletionResult:
    return CompletionResult(values=[sku for sku in ("SKU-100", "SKU-200") if sku.startswith(value)])


app = mcp.app

if __name__ == "__main__":
    stdio_context = MCPStdioContext(
        client_id="desktop-agent",
        owner_id="alice",
        auth={"sub": "alice", "role": "operator"},
    )
    mcp.run(transport="stdio", stdio_context=stdio_context)
```

Access `mcp.app` after registering decorators. Valid `mcp.run(transport=...)` values are `"streamable-http"` (default) and `"stdio"` (`"sse"` is invalid). Standalone `@mcp.tool()` shares the JSON-body dispatch path with `LitestarMCP.register_tool()`, preserving nested structs, empty lists, explicit `None`, reserved names, and `type_encoders`.

```bash
litestar mcp bridge --endpoint https://api.example.com/mcp --bearer-env MCP_ACCESS_TOKEN
litestar --app app.main:app mcp stdio
```

For embedding, use `run_stdio_streamable_http_bridge` (`litestar_mcp.mcp.bridge`) or `run_stdio` / `run_stdio_async` (`litestar_mcp.mcp.stdio`). Before a new `initialize`, the bridge resets negotiated state, keeps `2025-*` handshakes on `2025-*` even when `params._meta` contains `io.modelcontextprotocol/*` keys, waits on `tasks/result` without a read timeout, raises `RuntimeError` on non-JSON-RPC `2xx` JSON responses, and suppresses `stdout` writes when `request_id` is `None`.

## Skills Over MCP

Configure `MCPConfig(skills=MCPSkillsConfig(...))` to serve `<path>/<name>/SKILL.md` directories over `io.modelcontextprotocol/skills`, or load inline content with `Skill.from_content(...)` / `load_skill_from_markdown(...)`:

```python
from pathlib import Path

from litestar import Litestar
from litestar_mcp import LitestarMCP, MCPConfig, MCPSkillsConfig, Skill

inline_skill = Skill.from_content(
    "---\nname: triage\ndescription: Standard triage steps.\n---\n# Playbook\nVerify logs.\n",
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
                    list_changed=True,
                ),
            )
        )
    ]
)
```

`SkillCatalog.from_config` rejects symlinked skill directories, `SKILL.md` files, and auxiliary files. Both filesystem loading and `Skill.from_content` reject YAML anchors/aliases and verify SHA-256 digests on `resources/read` (`SkillIntegrityError`). Use `MCPConfig(skill_controllers=..., prompt_controllers=...)` for controller-based skills and prompts.

## Tool Execution and DI Errors

Outside HTTP dispatch, pass pre-resolved dependencies via `resolved_dependencies=...`. Caller arguments colliding with injected or DI parameter names raise `ToolArgumentError`:

```python
from typing import Annotated

from litestar_mcp import tool
from litestar_mcp.core.context import ToolContext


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

## Elicitation and Protected Tool State

Enable `MCPConfig(tool_request_state=MCPRequestStateConfig(...))` when tools return `MCPInputRequiredResult`, call `confirm_tool_call(message, confirmation_id=...)`, or annotate parameters with `Elicit(...)` / `Resolve(...)`. Continuation handles are single-use, expire, and bind to owner, tool name, and canonicalized arguments.

- **Single process:** `MCPRequestStateConfig(ttl_seconds=300, max_pending=1024)` (in-memory per `MCPConfig`).
- **Multi-worker Redis:** Pass `store=RedisRequestStateStore(redis_client)` (Redis 6.2+ with `set(..., ex=..., nx=True)` and `getdel(...)`), a `secret` of `>= 32` bytes, and a non-blank `namespace`.
- **Owner scoping:** Pass `owner_key=lambda ctx: ...` if subject IDs collide across tenants; on stdio, set `MCPStdioContext.owner_id`.
- **Untrusted metadata:** `MCPRequestContext.meta` is a frozen snapshot of `params._meta` (`None` on `QueueTaskExecutor` workers).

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
    ticket: str
    approved: bool


def build_state_config(redis_client: Any, signing_key: bytes) -> MCPConfig:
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
    if challenge := confirm_tool_call("Publish this report?", confirmation_id="publish-report"):
        return challenge
    return {"status": "published"}


@post("/releases/promote", mcp_tool="promote_release")
async def promote_release(
    approval: Annotated[ReleaseApproval, Elicit("Approve release promotion")],
) -> dict[str, str | bool]:
    return {"ticket": approval.ticket, "approved": approval.approved}
```

## Redacted Tool Audit Hooks

Wire `before_tool_call` and `after_tool_call` to a `SecurityEventSink` logging only argument keys, duration, and exception types, never raw values or secrets:

```python
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from litestar import Request
from litestar_mcp import LitestarMCP, MCPConfig
from litestar_security.accounts import SecurityEvent, SecurityEventSink


class AuditLogEventSink(SecurityEventSink):
    def __init__(self) -> None:
        self.events: list[SecurityEvent] = []

    async def emit(self, event: SecurityEvent) -> None:
        self.events.append(event)


audit_sink = AuditLogEventSink()


async def before_tool_audit(tool_name: str, arguments: dict[str, Any], request: Request[Any, Any, Any], /) -> None:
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
    MCPConfig(name="Audited MCP", before_tool_call=before_tool_audit, after_tool_call=after_tool_audit)
)
```

## Subscriptions, Binary Links, and Security

Pass a `ChannelsPlugin` to `MCPConfig(subscription_channels=channels, max_subscriptions_per_session=1024)` so `subscriptions/listen` fans out across replicas via `SubscriptionManager` (`MCP_SUBSCRIPTION_BROKER_CHANNEL`). Return `MCPResourceLink` for fetchable binary artifacts and pair with `litestar-security` `ProtectedResourceConfig` when sharing route auth:

```python
from litestar import Litestar, Response, get
from litestar.channels import ChannelsPlugin
from litestar.channels.backends.memory import MemoryChannelsBackend
from litestar_mcp import LitestarMCP, MCPConfig, MCPResourceLink
from litestar_security import SecurityConfig, SecurityPlugin, required
from litestar_security.providers.oauth import ProtectedResourceConfig


@get("/reports/latest-link", mcp_tool="generate_report")
async def generate_report() -> MCPResourceLink:
    return MCPResourceLink(name="report.pdf", uri="litestar://latest_report", mime_type="application/pdf", size=4)


@get("/reports/latest", mcp_resource="latest_report", mcp_resource_mime_type="application/pdf")
async def latest_report() -> Response[bytes]:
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
        LitestarMCP(MCPConfig(name="Protected MCP API", auth=required("oidc"), subscription_channels=channels)),
        SecurityPlugin(security_config),
    ],
)
```

## Description Bounds and Extra Options

`validate_tool_descriptions(...)` (`litestar_mcp.utils`) and `litestar mcp export-tool-spec --strict-bounds` check `max_tool_description_length`, `max_param_description_length`, and `max_output_field_description_length` recursively across `$defs`, `definitions`, `properties`, `items`, `prefixItems`, `additionalProperties`, `anyOf`, `oneOf`, and `allOf` (root schema summary exempt). `MCPConfig` also accepts `opt_keys`, `infer_http_method_annotations=True`, `ui_mime_types=None`, and `filter_app_only_tools=False`.
