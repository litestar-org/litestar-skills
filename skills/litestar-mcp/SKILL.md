---
name: litestar-mcp
description: "Use when working with litestar_mcp, LitestarMCP, MCP, MCPConfig, MCPSkillsConfig, LitestarA2A, A2AConfig, @mcp.tool/resource/prompt, mcp_tool=, or stdio MCP. Not for non-Litestar MCP SDK servers."
---

# litestar-mcp

`litestar-mcp` 0.22.3 exposes explicitly marked Litestar route handlers as [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) tools, resources, and prompts over JSON-RPC 2.0, and provides an optional [A2A 1.0](https://a2a-protocol.org/) adapter (`LitestarA2A` / `agent_to_a2a`) backed by `a2a-sdk`.

It implements Streamable HTTP `2026-07-28` (stateless default via `server/discover` and `subscriptions/listen` on `POST /mcp`) plus `2025-11-25`, `2025-06-18`, and `2025-03-26` session compatibility (`Mcp-Session-Id`, `initialize`, `GET`/`DELETE /mcp`).

## Code Style Rules

- Async all I/O; standalone `@mcp.tool` / `@mcp.resource` / `@mcp.prompt` callables may be sync only when non-blocking.
- Bind typed request bodies (`JSONBody[Struct]` or `msgspec.Struct` DTOs) on marked `POST`/`PUT`/`PATCH` routes instead of untyped `dict[str, Any]` parameters.
- Mark routes directly with `mcp_tool="name"`, `mcp_resource="name"`, or `mcp_prompt="name"` kwargs (Litestar stores them in `handler.opt`); leave internal routes unmarked.

## Quick Reference

```bash
pip install litestar-mcp          # core + httpx2 stdio bridge + streaming providers
pip install "litestar-mcp[a2a]"   # optional A2A 1.0 adapter (a2a-sdk)
```

### Capability & Transport Routing

| Need | Primary Surface | Endpoint / Notes |
| --- | --- | --- |
| Add MCP to existing Litestar app | `LitestarMCP(MCPConfig(...))` | `POST /mcp` (`GET`/`DELETE` for `2025-*` sessions only) |
| Standalone MCP or stdio server | `MCP(...)` + `@mcp.tool` / `resource` / `prompt` | `app = mcp.app` or `mcp.run(transport="stdio")` |
| Serve `SKILL.md` bundles (`skill://`) | `MCPSkillsConfig` / `Skill.from_content` | `skills/list`, `skills/get`, `resources/directory/read` |
| Reusable tool/prompt bundles | `SkillController` / `PromptController` | Registered via `MCPConfig` or routers |
| A2A 1.0 agent adapter | `LitestarA2A` / `agent_to_a2a(..., enable_http_json=True)` | `POST /a2a`, HTTP+JSON REST, `/.well-known/agent-card.json` |
| Durable MCP tasks & workflows | `QueueTaskExecutor` / `DurableWorkflowEngine` | Auto-enabled when `QueuePlugin` is registered |
| Distributed agent chat SSE | `QueuedAgentChatController` + `agent_turn_channel` | Owner-scoped channels via `emit_agent_frame` |
| Model provider streaming (`httpx2`) | `litestar_mcp.agent.providers` | Lazy exports (`AnthropicProvider`, `OpenAIProvider`, etc.) |
| Route auth & RFC 9728 metadata | `MCPConfig(auth=required(...))` + `SecurityPlugin` | `/.well-known/oauth-protected-resource` |
| Protected interactive tool state | `MCPRequestStateConfig` / `confirm_tool_call` | Single-use handles; `RedisRequestStateStore` for multi-worker |

### Core `MCPConfig` Options

| Option | Default | Purpose |
| --- | --- | --- |
| `base_path` | `"/mcp"` | URL prefix for the MCP endpoint |
| `name` / `instructions` | `None` | Server name (defaults to OpenAPI title) and instructions |
| `auth` / `guards` / `route_opt` | `None` | Auth policy (`auth` overrides `route_opt["auth"]`), guards, and `opt` inherited by MCP routes |
| `allowed_hosts` / `allowed_origins` | `None` | Host allowlist (HTTP `403` on mismatch) and `Origin` allowlist |
| `include_*` / `exclude_*` | `None` | Operation and OpenAPI tag allow/deny filters (`list` + `call`) |
| `tasks` | `None` | `bool \| MCPTaskConfig \| None` (auto-uses `QueueTaskExecutor` if `QueuePlugin` lacks `task_dependency_provider`) |
| `tool_request_state` | `None` | `MCPRequestStateConfig` for single-use continuation handles and `confirm_tool_call` |
| `skills` | `None` | `MCPSkillsConfig` for `io.modelcontextprotocol/skills` |
| `prompt_controllers` / `skill_controllers` | `()` | `PromptController` / `SkillController` classes or instances |
| `before_tool_call` / `after_tool_call` | `None` | Redacted dispatch observation hooks (errors logged and swallowed) |
| `subscription_channels` / `max_subscriptions_per_session` | `None` / `1024` | Channels fan-out backend and per-session subscription cap |
| `auto_output_schema` | `False` | Synthesize `outputSchema` from return types |
| `include_in_schema` | `False` | Include `/mcp` in generated OpenAPI |

Numeric and timeout fields reject booleans, non-finite floats (`nan`/`inf`), and non-positive values (`list_page_size`, `subscription_max_streams`, `max_subscriptions_per_session`, `stream_queue_capacity`, `session_ttl_seconds`, `subscription_keepalive_seconds`, `stream_cleanup_timeout`, and description caps). See [Stateless Protocol](references/stateless-protocol.md) and [Advanced Patterns](references/advanced-patterns.md) for protocol, stream, caching, and description-cap options.

### Route Marking & Tool Metadata

Mark routes directly in decorators, or attach `@mcp_tool` / `@mcp_prompt` for schemas, instructions, scopes, and task policies (`@mcp_prompt` + `LitestarMCP(prompts=[...])` registers standalone prompts):

```python
import msgspec
from litestar import get, post
from litestar.params import JSONBody
from litestar_mcp import mcp_tool


class CartItem(msgspec.Struct):
    """Validated cart mutation payload."""

    product_id: int
    quantity: int


@get("/products/{product_id:int}", mcp_resource="product", mcp_resource_template="shop://products/{product_id}")
async def get_product(product_id: int) -> dict[str, int | str]:
    """Fetch catalog details for one product."""
    return {"id": product_id, "name": "Widget"}


@post("/cart/items")
@mcp_tool(
    name="add_to_cart",
    description="Add a product item to the active shopping cart.",
    agent_instructions="Validate product_id via the product resource first.",
    when_to_use="Use after the user confirms SKU and quantity.",
    returns="Updated cart status.",
    scopes=["cart:write"],
    task_support="optional",
)
async def add_to_cart(data: JSONBody[CartItem]) -> dict[str, int | str]:
    """Add an item to the cart."""
    return {"product_id": data.product_id, "quantity": data.quantity, "status": "added"}
```

Successful non-error `dict` tool returns automatically emit both serialized JSON `content` and `structuredContent`, without requiring `auto_output_schema=True`. Return `MCPResourceLink` (or bounded `MCPBlobResource`) for binary data, or `MCPInputRequiredResult` / `confirm_tool_call(...)` for multi-round-trip input. HTTP method annotation inference maps `GET`, `HEAD`, and RFC 10008 `QUERY` routes (and combinations of those three) to `readOnlyHint: True`, `destructiveHint: False`, and `idempotentHint: True`.

### Request Context, DI, and Tool Execution

```python
from litestar import post
from litestar_mcp import MCPRequestContext, get_mcp_request_context


@post("/agent-session", mcp_tool="record_session")
async def record_session(note: str) -> dict[str, str]:
    """Record a note attached to the calling MCP client."""
    ctx: MCPRequestContext = get_mcp_request_context()
    if ctx.progress_token is not None:
        await ctx.report_progress(0.5, total=1.0, message="Recording session note")
    return {"client_id": ctx.client_id, "owner_id": ctx.owner_id or "anonymous", "note": note}
```

- **DI, Standalone Tools & `Tool.execute`**: Litestar `Provide(...)` and Dishka `app.state.dishka_container` dependencies are resolved at runtime and excluded from tool `inputSchema`. Synthesized typed tools (including standalone `@mcp.tool()`) dispatch inputs as JSON bodies preserving nested structs, lists, mappings, `None`, empty lists, reserved parameter names, `type_encoders`, and validation errors. Callers passing injected or unknown parameter names raise `ToolArgumentError` (`Tool.execute(arguments, resolved_dependencies=...)` and direct `execute_tool(...)`).
- **Skills (`MCPSkillsConfig` & `Skill.from_content`)**: Scans non-symlink directories and non-symlink regular files, rejects YAML aliases in `SKILL.md` frontmatter, and checks SHA-256 digests on `resources/read` (`SkillIntegrityError`).
- **Interactive State, Queues, Agents & A2A (`0.22.x`)**:
  - `MCPConfig(tool_request_state=MCPRequestStateConfig())` binds single-use continuation handles to caller owner, tool name, and canonicalized arguments (normalizing finite integer-valued floats, keeping `bool` distinct from `int`, rejecting non-finite floats). Use `RedisRequestStateStore` (with a `>= 32`-byte `secret` and non-blank `namespace`) across workers, and `confirm_tool_call(message, confirmation_id=...)` for explicit form-elicitation approval.
  - `MCPRequestContext.meta` exposes a read-only (`MappingProxyType` / `tuple`) snapshot of client-supplied `params._meta` on `tools/call` (inline calls and in-process tasks; `None` on `QueueTaskExecutor` workers).
  - `QueuedAgentChatController` sets `allow_client_dynamic_context = False` by default and matches `stream_turn()` owner resolution via `ToolContext._resolve_user_id()` (including `user_id` and rejecting `bool`).
  - `agent_turn_channel(turn_id, owner=...)` scopes live turn channels by owner; `emit_agent_frame` awaits `channels.wait_published(...)` when available so short-lived queue jobs flush frames before exiting.
  - `QueueTaskExecutor(principal_loader=...)` fails closed when `owner_id` is set and `principal_loader` raises or returns `None`. When `QueuePlugin` configures `task_dependency_provider`, `tasks=None` stays disabled with a warning while explicit `tasks=True` or `MCPTaskConfig()` raises `ImproperlyConfiguredException` (use `tasks=False` or `tasks=MCPTaskConfig(executor="in_process")`). `MCPTaskConfig` rejects `executor=True` and unrecognized strings.
  - `DurableWorkflowEngine(..., store_ttl_seconds=...)` pins run/node store TTLs (defaulting to `max(86_400, run_timeout_seconds + watchdog headroom)`).
  - `agent_to_a2a(..., tenant_header="X-A2A-Tenant", enable_http_json=True, owner_resolver=..., context_builder=..., task_store=...)` mounts JSON-RPC + HTTP+JSON A2A routes with tenant and owner isolation. MCP and A2A routes inherit the application's CSRF policy (no automatic `exclude_from_csrf=True`).
  - `litestar_mcp.agent.providers` lazily exports `httpx2`-backed streaming providers (`AnthropicProvider`, `OpenAIProvider`, `AzureOpenAIProvider`, `OpenRouterProvider`, `BedrockProvider`, `OllamaProvider`, `OpenAICompatibleProvider`); `ProviderTransport` adds `timeout=` with a streaming-safe default (`read=300.0`).

### CLI & JSON-RPC Transport

```bash
litestar mcp list-tools
litestar mcp export-tool-spec --strict-bounds
litestar mcp run add_to_cart
litestar mcp stdio
litestar mcp bridge --endpoint https://api.example.com/mcp --bearer-env MCP_ACCESS_TOKEN
```

Stateless `2026-07-28` calls require matching `MCP-Protocol-Version: 2026-07-28`, `Mcp-Method`, and `Mcp-Name` headers plus `params._meta` (`io.modelcontextprotocol/protocolVersion`, `io.modelcontextprotocol/clientCapabilities`).

<workflow>

## Workflow

1. **Install**: Run `pip install litestar-mcp` (plus `"litestar-mcp[a2a]"` for `LitestarA2A` / `agent_to_a2a`).
2. **Mark Surfaces**: Mark intended handlers with `mcp_tool=`, `mcp_resource=` (and `mcp_resource_template=`), or `mcp_prompt=`, using `JSONBody[Struct]` payloads.
3. **Configure Plugin**: Wire `LitestarMCP(MCPConfig(...))` (or standalone `MCP(...)` -> `app = mcp.app`), adding `skills=MCPSkillsConfig(...)`, `tasks=MCPTaskConfig(...)`, and `subscription_channels=...` for multi-replica SSE.
4. **Harden Access**: Set `MCPConfig(auth=required(...))` (overrides `route_opt["auth"]`), `allowed_hosts=[...]` in public deployments, `allowed_origins=[...]` for browsers, `tool_request_state=MCPRequestStateConfig()` for interactive tools, and `SecurityConfig(protected_resource=ProtectedResourceConfig(...))`. For custom auth middleware, subclass `litestar.middleware.ASGIMiddleware`.
5. **Verify**: Exercise `server/discover`, `tools/list`, `tools/call` (`structuredContent` on `dict` outputs), `resources/read`, and `skills/*`; confirm unmarked routes and disallowed hosts (`403`) fail.

</workflow>

<guardrails>

## Guardrails

- **Leave admin and internal routes unmarked** — never rely on `opt={"mcp_exclude": True}` (ignored); pair `include_tags`/`include_operations` with `auth` or `guards`.
- **Use `JSONBody[Struct]` DTOs** — untyped `dict[str, Any]` parameters weaken generated `inputSchema` and model tool calling.
- **Set `allowed_hosts` and `allowed_origins` at network boundaries** — prevents DNS-rebinding (`403`) and cross-origin browser abuse.
- **Delegate auth to `litestar-security` or `ASGIMiddleware`** — use `MCPConfig(auth=required(...))` (overrides `route_opt["auth"]`) and `ProtectedResourceConfig`; never import removed auth modules or legacy auth config classes.
- **Set CSRF exemptions explicitly** — MCP and A2A routes inherit Litestar's CSRF policy; pass the configured CSRF opt key in `route_opt` or `agent_card_route_opt` only when an exemption is intended.
- **Keep `before_tool_call` / `after_tool_call` redacted and observational** — log argument keys and error types, never secret values; hook exceptions are swallowed.
- **Protect interactive tool state and confirmations** — enable `MCPConfig(tool_request_state=MCPRequestStateConfig())` and return `confirm_tool_call(message, confirmation_id=...)` before destructive side effects (use `RedisRequestStateStore` with `>= 32`-byte `secret` and `namespace` across workers); treat `MCPRequestContext.meta` as untrusted read-only client input.
- **Prefer `MCPResourceLink` over inline `MCPBlobResource`** — keeps responses small and enforces route-level authorization on `resources/read`.
- **Keep `allow_client_dynamic_context = False` on `QueuedAgentChatController`** — derive dynamic context server-side from verified auth/tenant state.
- **Resolve stdio principals out of band** — pass `MCPStdioContext(...)` when launching `mcp.run(transport="stdio")`.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `LitestarMCP` registered in `app.plugins` (or standalone `app = mcp.app`)
- [ ] Exposed routes use typed `JSONBody[Struct]` DTOs and explicit `mcp_tool=` / `mcp_resource=` / `mcp_prompt=` markers
- [ ] `MCPConfig(auth=...)` / `guards`, `allowed_hosts`, `allowed_origins`, and CSRF opt keys match deployment boundaries
- [ ] Interactive confirmation tools enable `tool_request_state=MCPRequestStateConfig()` and return `confirm_tool_call(...)` before side effects
- [ ] `tools/call` on dict-returning tools emits `structuredContent`; injected parameters cannot be overridden (`ToolArgumentError`)
- [ ] `MCPSkillsConfig` / `Skill.from_content` rejects symlinks and YAML aliases and verifies SHA-256 digests
- [ ] `LitestarA2A` / `agent_to_a2a` exposes `/.well-known/agent-card.json`, `POST /a2a`, and HTTP+JSON routes with owner/tenant scoping
- [ ] Distributed queued turns use `QueuedAgentChatController`, owner-scoped `agent_turn_channel`, and fail-closed `QueueTaskExecutor`

</validation>

<example>

## Example

**Task:** Expose product listing as a resource and cart mutation as a tool while hiding internal metrics and validating `Host`.

```python
import msgspec
from litestar import Litestar, get, post
from litestar.params import JSONBody
from litestar_mcp import LitestarMCP, MCPConfig


class AddCartItem(msgspec.Struct):
    """Input payload for adding a catalog item to a cart."""

    product_id: str
    quantity: int


@get("/products", mcp_resource="product_list", tags=["public"])
async def list_products() -> list[dict[str, str]]:
    """List public catalog products."""
    return [{"id": "prod-1", "name": "Widget"}]


@post("/cart/items", mcp_tool="add_to_cart", tags=["public"])
async def add_to_cart(data: JSONBody[AddCartItem]) -> dict[str, str | int]:
    """Add a product to the user shopping cart."""
    return {"product_id": data.product_id, "quantity": data.quantity, "status": "added"}


@get("/internal/metrics")
async def metrics() -> dict[str, int]:
    """Internal metrics endpoint."""
    return {"cpu_percent": 12}


app = Litestar(
    route_handlers=[list_products, add_to_cart, metrics],
    plugins=[
        LitestarMCP(
            MCPConfig(
                name="E-Commerce API",
                include_tags=["public"],
                allowed_hosts=["api.example.com", "127.0.0.1:*"],
            )
        )
    ],
)
```

</example>

## References Index

- **[Advanced Patterns](references/advanced-patterns.md)** — standalone `MCP(...)`, stdio bridge, `MCPSkillsConfig` / `Skill.from_content`, `MCPRequestStateConfig` / `RedisRequestStateStore` / `confirm_tool_call`, `LitestarA2A` / `agent_to_a2a`, redacted `SecurityEventSink` audit hooks, Dishka per-run A2A scoping, multi-replica `subscription_channels`, `litestar_mcp.agent.providers`, and description bounds.
- **[Stateless Protocol](references/stateless-protocol.md)** — `2026-07-28` stateless vs `2025-*` sessions, `MCPConfig` protocol/stream/cache/session options, `allowed_hosts` `403`, cross-principal `404`, `structuredContent`, `MCPStreamableHTTPClient`, bridge handshake behavior, and tasks/skills extensions.
- **[litestar-security](../litestar-security/SKILL.md)** — `SecurityPlugin`, `SecurityConfig`, `ProtectedResourceConfig`, and `SecurityEventSink`.

## Official References

- <https://github.com/cofin/litestar-mcp>
- <https://pypi.org/project/litestar-mcp/>
- <https://modelcontextprotocol.io/>
- <https://a2a-protocol.org/>

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
