---
name: litestar-mcp
description: "Expose Litestar routes as MCP tools, resources, prompts, skills, and A2UI surfaces, plus A2A 0.3/1.0, ACP, and agent runtimes. Use when integrating litestar_mcp, mcp_tool=, or stdio MCP. Don't use for non-Litestar MCP SDK servers."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-mcp

`litestar-mcp` exposes marked Litestar route handlers as MCP tools, resources, prompts, completions, `skill://` bundles, and A2UI v1.0 surfaces over JSON-RPC 2.0 (`2026-07-28` stateless default plus `2025-*` session compatibility). It also includes A2A 0.3/1.0, ACP, and an `httpx2`-backed agent and workflow runtime.

## Rules

- Install only needed extras: `litestar-mcp` (core, `httpx2` stdio bridge, streaming providers), `[oauth]` (`pyjwt[crypto]`), `[a2a]` (`a2a-sdk>=1.4.1`), `[acp]` (`websockets`), `[opentelemetry]`, `[google-genai]`, `[queues]`.
- Async all I/O; standalone `@mcp.tool`, `@mcp.resource`, and `@mcp.prompt` callables may be sync only when non-blocking.
- Mark exposed routes explicitly with `mcp_tool=`, `mcp_resource=`, or `mcp_prompt=` (or `@mcp_tool` / `@mcp_resource` / `@mcp_prompt` for schemas, scopes, `version=`, and `task_support=`). Leave internal and admin routes unmarked; `opt={"mcp_exclude": True}` is ignored.
- Bind typed `JSONBody[Struct]` payloads (`msgspec.Struct`) on marked `POST`/`PUT`/`PATCH` routes instead of untyped `dict[str, Any]` so generated `inputSchema` stays strict.
- Rely on Litestar `Provide(...)` and Dishka DI: injected parameters are omitted from `inputSchema`, unused app/router/controller dependencies are omitted from `tools/list`, `prompts/list`, and `export-tool-spec`, and caller overrides raise `ToolArgumentError`.
- Protect network and auth boundaries explicitly: `MCPConfig(auth=...)` overrides `route_opt["auth"]`; configure `oauth=OAuthAuthConfig(...)` or `litestar-security` `required(...)`, plus `allowed_hosts` (HTTP `403` on mismatch), `allowed_origins`, `OutboundURLPolicy`, and `FileUriPolicy`. Never import removed top-level auth modules.
- Set CSRF opt keys explicitly in `route_opt` or `agent_card_route_opt` only when an exemption is intended; MCP, ACP, and A2A routes inherit Litestar's CSRF policy.
- Prefer `MCPResourceLink` over inline `MCPBlobResource` so responses stay small and enforce route-level auth on `resources/read`. Successful non-error `dict` returns emit both JSON `content` and `structuredContent` automatically.
- Enable `MCPConfig(tool_request_state=MCPRequestStateConfig(...))` before using `confirm_tool_call(...)` or declarative `Elicit`/`Resolve` (use `RedisRequestStateStore` with a `>= 32`-byte `secret` and non-blank `namespace` across workers). Treat `MCPRequestContext.meta` (frozen `MappingProxyType` / `tuple`) as untrusted client input.
- Keep `before_tool_call` and `after_tool_call` redacted (keys, duration, exception type only; exceptions are swallowed).
- Keep `allow_client_dynamic_context = False` on `QueuedAgentChatController` and `allow_client_mcp_servers = False` on `ACPProxyConfig`. Pass `MCPStdioContext` or `ACPStdioContext` for stdio principals.
- Test over real ASGI transport using `AsyncTestClient` + `MCPStreamableHTTPClient` and assert `validate_mcp_readiness(app, strict=True).ok`. Use `MockModelClient`, `StaticTokenVerifier`, `LocalProvider`, `MemorySessionStore`, `MemoryOAuthTokenStorage`, and `BoundedInMemoryTaskStore` in unit tests.
- Numeric and timeout fields on `MCPConfig` reject `bool`, `nan`/`inf`, and non-positive values (`max_blob_bytes` and `cache_ttl_ms` allow `0`).

## Minimal Example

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
    """Add a product to the shopping cart."""
    return {"product_id": data.product_id, "quantity": data.quantity, "status": "added"}


app = Litestar(
    route_handlers=[list_products, add_to_cart],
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

assert validate_mcp_readiness(app).ok
```

## References

| Read when you need | File |
| --- | --- |
| `2026-07-28` stateless vs `2025-*` session routing, `2025-11-25` task payloads, `MCPConfig` stream/cache options, `MCPStreamableHTTPClient`, completions, elicitation, `ASYNCAPI_INSTALLED` | [stateless-protocol.md](references/stateless-protocol.md) |
| `OAuthAuthConfig`, `JWTVerifier`, `IntrospectionTokenVerifier`, `TokenInfoVerifier` (opaque Google/OIDC), `OAuthProxyConfig`, `MCPMiddleware` stack, `SpanManager.configure_tracer`, `validate_mcp_readiness` | [oauth-and-middleware.md](references/oauth-and-middleware.md) |
| `mount()`, `Provider`/`Transform` pipeline, `CodeMode`, `create_proxy`, `OpenAPIProvider`/`MCP.from_openapi`, `ClientGroup`/`OAuthClientProvider`, all `litestar mcp` and `litestar acp` CLI commands | [composition-clients-and-cli.md](references/composition-clients-and-cli.md) |
| `A2UIConfig`, `UISurface`, `register_dual_ui_surface`, `A2AA2UIConfig`, `export_aistudio_project` | [ui-and-aistudio.md](references/ui-and-aistudio.md) |
| `Agent` modes/schemas, streaming `httpx2` providers and default models, classifiers (`thought_tokens`/`finish_reason`), 7 runtime hooks, `DynamicWorkflow`, `DurableWorkflowEngine`, `QueuedAgentChatController` | [agents-workflows-and-providers.md](references/agents-workflows-and-providers.md) |
| `LitestarACP`, `ACPConfig`, `ACPProxyConfig`, `agent_to_acp`/`acp_to_tools`/`acp_to_a2a`, `LitestarA2A` (0.3 + 1.0 dual serving), `A2AConfig.telemetry`/`build_a2a_plugins`, `BoundedInMemoryTaskStore`, `FileUriPolicy` | [acp-and-a2a.md](references/acp-and-a2a.md) |
| Standalone `MCP(...)`, stdio/bridge, `MCPSkillsConfig`/`Skill.from_content`/`load_skill_from_markdown`, `ToolArgumentError`, `MCPRequestStateConfig`/`RedisRequestStateStore`, `SecurityEventSink` hooks, `subscription_channels`, description bounds | [advanced-patterns.md](references/advanced-patterns.md) |

When sharing route auth, RFC 9728 metadata, or `SecurityEventSink` with a broader Litestar app, pair with the `litestar-security` skill; for Channels backends behind `subscription_channels`, see the `litestar` skill.
