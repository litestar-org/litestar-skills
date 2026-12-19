---
name: litestar-mcp
description: "Use when working with litestar_mcp, LitestarMCP, MCP, MCPConfig, MCPSkillsConfig, LitestarA2A, A2AConfig, LitestarACP, ACPConfig, A2UIConfig, OAuthAuthConfig, MCPMiddleware, CodeMode, OpenAPIProvider, @mcp.tool/resource/prompt/completion, mcp_tool=, or stdio MCP. Not for non-Litestar MCP SDK servers."
---

# litestar-mcp

`litestar-mcp` 0.25.0 exposes explicitly marked Litestar route handlers as [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) tools, resources, prompts, completions, and A2UI v1.0 surfaces over JSON-RPC 2.0, alongside optional [A2A 1.0](https://a2a-protocol.org/) (`LitestarA2A` / `agent_to_a2a`), [ACP](https://agentclientprotocol.com/) (`LitestarACP` / `agent_to_acp`), and an `httpx2`-backed multi-provider agent and graph-workflow runtime.

It implements Streamable HTTP `2026-07-28` (stateless default via `server/discover` and `subscriptions/listen` on `POST /mcp`) plus `2025-11-25`, `2025-06-18`, and `2025-03-26` session compatibility (`Mcp-Session-Id`, `initialize`, `GET`/`DELETE /mcp`).

## Code Style Rules

- Async all I/O; standalone `@mcp.tool` / `@mcp.resource` / `@mcp.prompt` callables may be sync only when non-blocking.
- Bind typed request bodies (`JSONBody[Struct]` or `msgspec.Struct` DTOs) on marked `POST`/`PUT`/`PATCH` routes instead of untyped `dict[str, Any]` parameters.
- Mark routes directly with `mcp_tool="name"`, `mcp_resource="name"`, or `mcp_prompt="name"` kwargs (Litestar stores them in `handler.opt`); leave internal routes unmarked.

## Quick Reference

```bash
pip install litestar-mcp                    # core + httpx2 stdio bridge + streaming providers
pip install "litestar-mcp[oauth]"           # built-in OAuth 2.1 JWT/proxy (pyjwt[crypto])
pip install "litestar-mcp[a2a]"             # A2A 1.0 adapter (a2a-sdk>=1.4.1)
pip install "litestar-mcp[acp]"             # ACP WebSocket/stdio server & bridge (websockets)
pip install "litestar-mcp[opentelemetry]"   # OpenTelemetry spans & TelemetryMiddleware
pip install "litestar-mcp[google-genai]"    # GoogleGenAIClient SDK extra
pip install "litestar-mcp[queues]"          # durable MCP tasks & queued agent workflows
```

### Capability & Transport Routing

| Need | Primary Surface | Reference |
| --- | --- | --- |
| Add MCP to existing Litestar app | `LitestarMCP(MCPConfig(...))` on `POST /mcp` | [Stateless Protocol](references/stateless-protocol.md) |
| Standalone MCP, stdio, or bridge | `MCP(...)` + `@mcp.tool` / `resource` / `prompt` / `completion` | [Advanced Patterns](references/advanced-patterns.md) |
| Serve `SKILL.md` bundles (`skill://`) | `MCPSkillsConfig` / `Skill.from_content` / `load_skill_from_markdown` | [Advanced Patterns](references/advanced-patterns.md) |
| Built-in OAuth 2.1 or `litestar-security` | `OAuthAuthConfig` (`JWTVerifier`, `OAuthProxyConfig`) or `MCPConfig(auth=required(...))` | [OAuth & Middleware](references/oauth-and-middleware.md) |
| JSON-RPC middleware & readiness checks | `MCPConfig(middleware=[...])` + `validate_mcp_readiness` | [OAuth & Middleware](references/oauth-and-middleware.md) |
| Composition, transforms, CodeMode, proxy, OpenAPI | `mount()`, `Namespace`, `VersionFilter`, `CodeMode`, `create_proxy`, `MCP.from_openapi` | [Composition, Clients & CLI](references/composition-clients-and-cli.md) |
| Multi-transport MCP clients | `StreamableHTTPTransport`, `StdioClientTransport`, `ClientGroup`, `OAuthClientProvider` | [Composition, Clients & CLI](references/composition-clients-and-cli.md) |
| Declarative A2UI v1.0 & AI Studio export | `A2UIConfig`, `UISurface`, `register_dual_ui_surface`, `export_aistudio_project` | [A2UI & AI Studio](references/ui-and-aistudio.md) |
| Agents, classifiers, hooks, & graph workflows | `Agent`, `AgentGroup`, `litestar_mcp.agent.classifiers`, `hooks`, `DynamicWorkflow` | [Agents, Workflows & Providers](references/agents-workflows-and-providers.md) |
| ACP WebSocket/stdio & A2A 1.0 adapters | `LitestarACP` / `agent_to_acp`, `LitestarA2A` / `agent_to_a2a` | [ACP & A2A](references/acp-and-a2a.md) |
| Protected interactive tool state & elicitation | `MCPRequestStateConfig`, `confirm_tool_call`, `Elicit`, `Resolve` | [Advanced Patterns](references/advanced-patterns.md) |

### Core `MCPConfig` Options

| Option | Default | Purpose |
| --- | --- | --- |
| `base_path` | `"/mcp"` | URL prefix for the MCP endpoint |
| `name` / `instructions` | `None` | Server name (defaults to OpenAPI title) and instructions |
| `auth` / `oauth` / `guards` / `route_opt` | `None` | Route auth (`auth` overrides `route_opt["auth"]`), built-in `OAuthAuthConfig`, guards, and `opt` |
| `allowed_hosts` / `allowed_origins` | `None` | Host allowlist (HTTP `403` on mismatch) and `Origin` allowlist |
| `include_*` / `exclude_*` | `None` | Operation and OpenAPI tag allow/deny filters (`list` + `call`) |
| `providers` / `transforms` | `()` | Composed `Provider` catalogs (`mount`, proxy, OpenAPI) and `Transform` pipeline (`Namespace`, `VersionFilter`, `CodeMode`) |
| `middleware` / `telemetry` | `()` / `None` | `MCPMiddleware` stack and OpenTelemetry `TelemetryConfig` |
| `a2ui` / `completions` | `None` | `A2UIConfig` for `org.a2ui/ui` surfaces and `CompletionRegistry` |
| `tasks` | `None` | `bool \| MCPTaskConfig \| None` (`max_tasks_per_owner=1024`; auto-uses `QueueTaskExecutor` when eligible) |
| `tool_request_state` | `None` | `MCPRequestStateConfig` for single-use continuation handles and `confirm_tool_call` |
| `skills` | `None` | `MCPSkillsConfig` (`exclude_skills=frozenset()`) for `io.modelcontextprotocol/skills` |
| `prompt_controllers` / `skill_controllers` | `()` | `PromptController` / `SkillController` classes or instances |
| `before_tool_call` / `after_tool_call` | `None` | Redacted dispatch observation hooks (errors logged and swallowed) |
| `subscription_channels` / `max_subscriptions_per_session` | `None` / `1024` | Channels fan-out backend and per-session subscription cap |
| `auto_output_schema` / `include_in_schema` | `False` | Synthesize `outputSchema` from return types; include `/mcp` in OpenAPI |

Numeric and timeout fields reject booleans, non-finite floats (`nan`/`inf`), and non-positive values. See [Stateless Protocol](references/stateless-protocol.md) for stream, cache, and protocol options.

### Route Marking & Tool Metadata

Mark routes directly in decorators, or attach `@mcp_tool` / `@mcp_resource` / `@mcp_prompt` for schemas, instructions, scopes, `version=`, and task policies (`MCPOptKeys` supports `version`, `tool_version`, `resource_version`, and `prompt_version`):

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
    version="1.0.0",
)
async def add_to_cart(data: JSONBody[CartItem]) -> dict[str, int | str]:
    """Add an item to the cart."""
    return {"product_id": data.product_id, "quantity": data.quantity, "status": "added"}
```

Successful non-error `dict` tool returns emit both serialized JSON `content` and `structuredContent` automatically. Return `MCPResourceLink` (or bounded `MCPBlobResource`) for binary data, `a2ui_tool_result(...)` for A2UI surfaces, or `MCPInputRequiredResult` / `confirm_tool_call(...)` / declarative `Elicit` for interactive input. HTTP method annotation inference maps `GET`, `HEAD`, and RFC 10008 `QUERY` routes to `readOnlyHint: True`, `destructiveHint: False`, and `idempotentHint: True`.

### Request Context, DI, and CLI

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

Litestar `Provide(...)` and Dishka `app.state.dishka_container` dependencies are resolved at runtime and excluded from tool `inputSchema`. Callers passing injected or unknown parameter names raise `ToolArgumentError`. `MCPRequestContext.meta` exposes a deeply frozen (`MappingProxyType` / `tuple`) snapshot of client-supplied `params._meta` on `tools/call` (inline and in-process tasks; `None` on `QueueTaskExecutor` workers).

```bash
litestar mcp list-tools
litestar mcp validate --strict
litestar mcp inspect
litestar mcp install claude-code --dry-run
litestar mcp export-tool-spec --strict-bounds
litestar mcp stdio
litestar mcp bridge --endpoint https://api.example.com/mcp --bearer-env MCP_ACCESS_TOKEN
litestar acp stdio
```

<workflow>

## Workflow

1. **Install**: Run `pip install litestar-mcp` plus only the extras needed (`oauth`, `a2a`, `acp`, `opentelemetry`, `google-genai`, `queues`).
2. **Mark Surfaces**: Mark intended handlers with `mcp_tool=`, `mcp_resource=` (and `mcp_resource_template=`), `mcp_prompt=`, or `@mcp_completion`, using `JSONBody[Struct]` payloads.
3. **Configure Plugin**: Wire `LitestarMCP(MCPConfig(...))` (or standalone `MCP(...)` -> `app = mcp.app`), composing `providers`/`transforms`, `middleware`, `skills=MCPSkillsConfig(...)`, `a2ui=A2UIConfig()`, `tasks=MCPTaskConfig(...)`, and `subscription_channels=...` as needed.
4. **Configure Access**: Use `MCPConfig(oauth=OAuthAuthConfig(...))` or `MCPConfig(auth=required(...))` with `SecurityPlugin`, set `allowed_hosts` / `allowed_origins` at network boundaries, and enable `tool_request_state=MCPRequestStateConfig()` for interactive confirmation flows.
5. **Verify**: Run `validate_mcp_readiness(app, strict=True)` (or `litestar mcp validate`) and test `server/discover`, `tools/list`, `tools/call`, `resources/read`, and `skills/*` over `AsyncTestClient` + `MCPStreamableHTTPClient`.

</workflow>

<guardrails>

## Guardrails

- **Leave admin and internal routes unmarked**: never rely on `opt={"mcp_exclude": True}` (ignored); pair `include_tags`/`include_operations` with `auth`, `oauth`, or `guards`.
- **Use `JSONBody[Struct]` DTOs**: untyped `dict[str, Any]` parameters weaken generated `inputSchema` and model tool calling.
- **Set `allowed_hosts`, `allowed_origins`, and `OutboundURLPolicy` at network boundaries**: blocks DNS-rebinding (`403`), cross-origin abuse, and SSRF on proxies, OpenAPI imports, OAuth verifiers, and A2A file URIs (`FileUriPolicy`).
- **Use `litestar_mcp.mcp.auth` or `litestar-security` for auth**: use `OAuthAuthConfig` (`JWTVerifier`, `IntrospectionTokenVerifier`, `OAuthProxyConfig`) or `MCPConfig(auth=required(...))` with `ProtectedResourceConfig`; never import removed top-level auth modules.
- **Set CSRF exemptions explicitly**: MCP, ACP, and A2A routes inherit Litestar's CSRF policy; pass the configured CSRF opt key in `route_opt` or `agent_card_route_opt` only when an exemption is intended.
- **Keep `before_tool_call` / `after_tool_call` redacted and observational**: log argument keys and error types, never secret values; hook exceptions are swallowed.
- **Protect interactive tool state and confirmations**: enable `MCPConfig(tool_request_state=MCPRequestStateConfig())` and return `confirm_tool_call(...)` or declarative `Elicit` before destructive side effects (use `RedisRequestStateStore` with `>= 32`-byte `secret` and `namespace` across workers); treat `MCPRequestContext.meta` as untrusted client input.
- **Prefer `MCPResourceLink` over inline `MCPBlobResource`**: keeps responses small and enforces route-level authorization on `resources/read`.
- **Keep `allow_client_dynamic_context = False` on `QueuedAgentChatController`** and `allow_client_mcp_servers = False` on `ACPProxyConfig`: derive dynamic context and injected MCP servers from verified server-side state.
- **Resolve stdio principals out of band**: pass `MCPStdioContext(...)` or `ACPStdioContext(...)` when launching stdio servers.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `LitestarMCP` registered in `app.plugins` (or standalone `app = mcp.app`) and passes `validate_mcp_readiness(app)`
- [ ] Exposed routes use typed `JSONBody[Struct]` DTOs and explicit `mcp_tool=` / `mcp_resource=` / `mcp_prompt=` markers
- [ ] `MCPConfig(auth=...)` / `oauth` / `guards`, `allowed_hosts`, `allowed_origins`, `OutboundURLPolicy`, and CSRF opt keys match deployment boundaries
- [ ] Interactive confirmation tools enable `tool_request_state=MCPRequestStateConfig()` and return `confirm_tool_call(...)` or `Elicit` before side effects
- [ ] `tools/call` on dict-returning tools emits `structuredContent`; injected parameters cannot be overridden (`ToolArgumentError`)
- [ ] `MCPSkillsConfig` / `Skill.from_content` rejects symlinks and YAML aliases and verifies SHA-256 digests
- [ ] `LitestarACP` / `LitestarA2A` endpoints enforce host/origin, tenant, `FileUriPolicy`, and owner isolation

</validation>

<example>

## Example

**Task:** Expose product listing as a resource and cart mutation as a tool while hiding internal metrics, validating `Host`, and running strict readiness checks.

```python
import msgspec
from litestar import Litestar, get, post
from litestar.params import JSONBody
from litestar_mcp import LitestarMCP, MCPConfig, validate_mcp_readiness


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

report = validate_mcp_readiness(app)
assert report.ok
```

</example>

## References Index

- **[Stateless Protocol](references/stateless-protocol.md)** — `2026-07-28` stateless vs `2025-*` sessions, `MCPConfig` protocol/stream/cache options, `MCPStreamableHTTPClient`, `SubscriptionManager`, `ASYNCAPI_INSTALLED`, completions, elicitation, and owner-indexed tasks.
- **[OAuth 2.1, Middleware & Readiness](references/oauth-and-middleware.md)** — `OAuthAuthConfig`, `JWTVerifier`, `IntrospectionTokenVerifier`, `StaticTokenVerifier`, `OAuthProxyConfig`, `MCPMiddleware` stack, OpenTelemetry `SpanManager.configure_tracer`, and `validate_mcp_readiness`.
- **[Composition, Clients & CLI](references/composition-clients-and-cli.md)** — `mount()`, `Provider`/`Transform` pipeline, `CodeMode`, `create_proxy`, `OpenAPIProvider` / `MCP.from_openapi`, `ClientGroup` / `OAuthClientProvider`, and all 12 `litestar mcp` + 2 `litestar acp` CLI commands.
- **[A2UI v1.0 & AI Studio Export](references/ui-and-aistudio.md)** — `A2UIConfig`, `UISurface` component builder, `register_dual_ui_surface`, `A2AA2UIConfig`, and `export_aistudio_project`.
- **[Agents, Workflows & Providers](references/agents-workflows-and-providers.md)** — `Agent` modes/schemas, 18 `httpx2` streaming providers with `0.25.0` defaults, structured classifiers, 7 runtime hooks, `DynamicWorkflow` graphs, `DurableWorkflowEngine`, and `QueuedAgentChatController`.
- **[ACP & A2A 1.0](references/acp-and-a2a.md)** — `LitestarACP`, `ACPConfig`, `ACPProxyConfig`, `agent_to_acp` / `acp_to_tools` / `acp_to_a2a`, `LitestarA2A`, `BoundedInMemoryTaskStore`, `FileUriPolicy`, and per-run Dishka scoping.
- **[Advanced Patterns](references/advanced-patterns.md)** — standalone `MCP(...)`, stdio bridge, `MCPSkillsConfig` / `Skill.from_content` / `load_skill_from_markdown`, `ToolArgumentError`, `MCPRequestStateConfig` / `RedisRequestStateStore`, `SecurityEventSink` audit hooks, `subscription_channels`, and description bounds.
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
