# litestar-mcp — Stateless Protocol Reference

`litestar-mcp` implements MCP Streamable HTTP (`SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26")`):

- **Default `2026-07-28` mode:** Stateless and request-scoped on `POST /mcp`. `GET /mcp` and `DELETE /mcp` return `405 Method Not Allowed`, and `_MODERN_DISALLOWED_METHODS` (`initialize`, `ping`, `resources/subscribe`, `resources/unsubscribe`, `logging/setLevel`) return `-32601` (`404`).
- **Pre-`2026-07-28` compatibility (`2025-11-25`, `2025-06-18`, `2025-03-26`):** Supports stateful sessions (`initialize` issues `Mcp-Session-Id` stored in `MCPSessionStore` with `session_ttl_seconds=3600.0`), `notifications/initialized`, `ping`, `GET /mcp` SSE (`enable_get_sse=True`), `DELETE /mcp` session termination, `resources/subscribe`, `resources/unsubscribe`, and `logging/setLevel`.

## Protocol Modes & Removed Legacy Surfaces

| Feature | `2026-07-28` Stateless Mode | Pre-`2026-07-28` (`2025-*`) / Replacement |
| --- | --- | --- |
| `initialize` / `notifications/initialized` / `ping` | Disallowed (`-32601` / `404`) | Supported for `2025-*` clients |
| Sessions and `Mcp-Session-Id` | Omitted — self-describing requests | Supported via `MCPSessionStore` (`session_ttl_seconds=3600.0`) |
| `GET /mcp` SSE stream | Disallowed (`405`) — use `subscriptions/listen` | Supported when `enable_get_sse=True` |
| `DELETE /mcp` session termination | Disallowed (`405`) | Terminates `Mcp-Session-Id` session |
| `resources/subscribe`, `resources/unsubscribe`, `logging/setLevel` | Disallowed (`-32601` / `404`) | Supported for `2025-*` sessions |
| Replay | Removed | `subscriptions/listen` filters |
| `GET /.well-known/mcp-server.json` | Removed | `server/discover` |
| `MCPConfig.register_agent_card` & MCP-owned `agent-card.json` | Removed | `LitestarA2A` (`litestar-mcp[a2a]`) or `agent_to_a2a` |
| Legacy top-level auth module & `MCPConfig.register_oauth_protected_resource` | Removed | Built-in `litestar_mcp.mcp.auth` (`OAuthAuthConfig`) or `litestar-security` (`MCPConfig(auth=required(...))`, `ProtectedResourceConfig`) |

In `2026-07-28` mode, `/mcp` accepts only `POST` (and `OPTIONS`) — `GET` and `DELETE` are reserved for `2025-*` sessions (`enable_get_sse=True`).

## Host Validation, CSRF, Numeric Bounds, and `structuredContent`

- **`allowed_hosts` (`list[str] | None = None`)**: Validates incoming `Host` headers on MCP routes and rejects missing or disallowed hosts with HTTP `403 Forbidden` (guards against DNS rebinding).
- **Session owner isolation (`404 Not Found`)**: Unknown, expired, and cross-principal `Mcp-Session-Id` values all return `404 Not Found` so session existence is not leaked across callers.
- **CSRF & auth precedence**: MCP (`POST`/`GET`/`DELETE`) and A2A routes inherit Litestar's CSRF policy instead of forcing `exclude_from_csrf=True`. `MCPConfig.auth` overrides `route_opt["auth"]` on the mounted MCP router.
- **Numeric and timeout validation**: `MCPConfig.__post_init__` rejects `bool` values (`isinstance(..., bool)`), non-finite floats (`nan`/`inf`), and non-positive values on `session_ttl_seconds`, `subscription_keepalive_seconds`, `stream_cleanup_timeout`, `list_page_size`, `subscription_max_streams`, `max_subscriptions_per_session`, `stream_queue_capacity`, and description length caps (`max_blob_bytes` and `cache_ttl_ms` require `>= 0`). `MCPTaskConfig` rejects `executor=True` and unrecognized strings (only `None`, `False`, `"in_process"`, or `MCPTaskExecutor`).
- **Automatic `structuredContent` and `QUERY` annotations**: Successful non-error tool calls returning a plain `dict` (that is not a content-block result) emit both JSON-serialized `content` and `structuredContent` automatically. `infer_http_method_annotations()` maps `GET`, `HEAD`, and RFC 10008 `QUERY` routes (and combinations of them) to `readOnlyHint: True`, `destructiveHint: False`, and `idempotentHint: True`; mixed safe/unsafe methods remain uninferred.

## Request Metadata And `MCPStreamableHTTPClient`

Every request supplies the protocol version, JSON-RPC method, and client capabilities in both `params._meta` and matching HTTP headers. Calls that address a tool, resource, prompt, skill, directory, or task also supply a matching `Mcp-Name` header (`tools/call` -> `params.name`, `resources/read` -> `params.uri`, `prompts/get` -> `params.name`, `tasks/*` -> `params.taskId`, `skills/get` -> `params.uri`, `resources/directory/read` -> `params.uri`). Tool schemas declaring `x-mcp-header` properties require matching `Mcp-Param-<Header>` headers when non-null (checked across wire-name aliases, `_mcp_param_*` reserved aliases, and flattened `data` body fields). `prepare_mcp_request` leaves non-mapping `params` or `params._meta` (including explicit `null`) untouched so the server returns JSON-RPC `-32602`, and `2025-*` requests with non-object `params._meta` echo the client's `MCP-Protocol-Version` header. `MCPRequestContext.meta` exposes a deeply frozen (`MappingProxyType` / `tuple`) read-only snapshot of `params._meta` on `tools/call` (`None` on distributed `QueueTaskExecutor` workers).

| Surface | Key / Header | Purpose |
| --- | --- | --- |
| `params._meta` | `io.modelcontextprotocol/protocolVersion` | `"2026-07-28"` (for modern stateless mode; `2025-*` uses `initialize`) |
| `params._meta` | `io.modelcontextprotocol/clientCapabilities` | Client capability object (`{}` when none) |
| `params._meta` | `io.modelcontextprotocol/clientInfo` | Optional `{"name": ..., "version": ...}` |
| `params._meta` | `progressToken` | Optional string or integer token enabling `notifications/progress` SSE streaming |
| HTTP header | `MCP-Protocol-Version` | Must match `params._meta["io.modelcontextprotocol/protocolVersion"]` |
| HTTP header | `Mcp-Method` | Must match the JSON-RPC `method` |
| HTTP header | `Mcp-Name` | Required for `tools/call`, `resources/read`, `prompts/get`, `tasks/*`, `skills/get`, and `resources/directory/read` |
| HTTP header | `Mcp-Param-<Header>` | Required when an `x-mcp-header`-annotated tool argument is non-null |

Use `MCPStreamableHTTPClient`, `prepare_mcp_request`, and `mcp_request_headers` from `litestar_mcp.mcp.client` (`httpx2`-backed) to stamp `_meta` and transport headers automatically:

```python
from litestar_mcp.mcp.client import (
    MCPStreamableHTTPClient,
    mcp_request_headers,
    prepare_mcp_request,
)

raw_message = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "lookup_product", "arguments": {"sku": "sku-1"}},
}
prepared = prepare_mcp_request(raw_message)
headers = mcp_request_headers(prepared)


async def call_remote_mcp() -> object:
    """Invoke a remote stateless MCP endpoint over Streamable HTTP."""
    async with MCPStreamableHTTPClient("https://api.example.com/mcp") as client:
        await client.list_tools()
        return await client.call_tool("lookup_product", {"sku": "sku-1"})
```

## Protocol, Stream, Pagination, and Caching `MCPConfig` Options

`subscriptions/listen` provides filtered streams over `POST /mcp` in `2026-07-28` mode (while `GET /mcp` SSE remains available for `2025-*` sessions when `enable_get_sse=True`), gated by `subscription_authorizer: Callable[[Request, str], bool | Awaitable[bool]] | None`. Requests with `params._meta.progressToken` stream `notifications/progress` (and RFC 5424 `notifications/message` via `MCPRequestContext.log(level, data, logger=None)` when `logging=True`) before the final JSON-RPC result.

| Option | Default | Purpose |
| --- | --- | --- |
| `subscription_max_streams` | `10000` | Max concurrent SSE streams across server |
| `max_subscriptions_per_session` | `1024` | Max concurrent subscriptions per session |
| `subscription_keepalive_seconds` | `15.0` | Seconds between SSE keepalive pings |
| `stream_queue_capacity` | `256` | Max queued progress notifications per stream |
| `stream_cleanup_timeout` | `5.0` | Seconds allowed for cooperative stream producer cleanup |
| `subscription_channels` / `subscription_authorizer` | `None` | Channels fan-out backend and sync/async `(request, uri) -> bool` gate |
| `enable_get_sse` / `session_ttl_seconds` | `True` / `3600.0` | Pre-`2026-07-28` `GET` SSE streams and `Mcp-Session-Id` TTL |
| `list_page_size` / `max_blob_bytes` | `100` / `25 * 1024 * 1024` | Pagination cursor page size and inline base64 blob limit (`None` disables) |
| `logging` / `default_log_level` | `True` / `"info"` | Enable `capabilities.logging`, `logging/setLevel`, initial RFC 5424 level |
| `cache_ttl_ms` / `cache_scope` | `0` / `"private"` | Response cache lifetime (ms) and caller sharing scope (`"private"` vs `"public"`) |
| `tool_request_state` | `None` | `MCPRequestStateConfig` enabling expiring, single-use continuation handles |

Cacheable methods are `server/discover`, `tools/list`, `resources/list`, `resources/templates/list`, `resources/read`, `prompts/list`, `skills/list`, and `skills/get`. Never set `cache_scope="public"` on responses derived from `request.user` or `request.auth`.

## Tasks, Skills, Completions, Elicitation, and AsyncAPI Metadata

- **Tasks (`MCPTaskConfig`)**: `MCPConfig(tasks=MCPTaskConfig(max_tasks_per_owner=1024))` (or `tasks=True`) enables `io.modelcontextprotocol/tasks` backed by a Litestar `Store` (`MCPTaskStore` indexes tasks by owner via `list_tasks` and `get_result`). When `QueuePlugin` has no `task_dependency_provider`, `QueueTaskExecutor` is auto-wired unless `tasks=False` or `executor="in_process"` / `False`. If `QueuePlugin` configures `task_dependency_provider`, implicit `tasks=None` stays disabled with a warning, and explicit `tasks=True` / `MCPTaskConfig()` raises `ImproperlyConfiguredException`.
- **Skills (`MCPSkillsConfig`, `SkillSource`, `FilesystemSkillSource`, `Skill.build`, `Skill.from_content`, `load_skill_from_markdown`)**: `SkillCatalog.from_config` composes `paths` first (via `FilesystemSkillSource(exclude_skills=...)`) followed by async request-aware `sources`, honoring `MCPSkillsConfig.exclude_skills`, advertising `capabilities.extensions["io.modelcontextprotocol/skills"]` in `server/discover`, and verifying SHA-256 digests on `resources/read`.
- **Completions (`litestar_mcp.mcp.completions`)**: Register argument autocomplete handlers via `@mcp_completion(prompt=..., argument=...)` or `@mcp.completion(...)` (`CompletionRegistry`, `CompletionResult`, `MCPConfig(completions=...)`).
- **Declarative Elicitation (`litestar_mcp.mcp.elicitation`)**: Annotate handler parameters with `Elicit(...)` and `Resolve(...)` to collect typed form or URL user input mid-call (`ElicitationDeclinedError`, `ElicitationResponse`) alongside `MCPInputRequiredResult` and `confirm_tool_call(...)`.
- **Versioning, Subscriptions, & AsyncAPI**: `MCPOptKeys` exposes `version`, `tool_version`, `resource_version`, and `prompt_version`. `SubscriptionManager` (`litestar_mcp.core.sse`, channel `MCP_SUBSCRIPTION_BROKER_CHANNEL`) supports loop-safe synchronous `start()`. `litestar_mcp.core.typing` exposes `ASYNCAPI_INSTALLED` and `ASYNCAPI_OPT_KEY` for optional AsyncAPI documentation metadata.

## Multi-Round-Trip Results & Migrating a Client

Tools, resources, and prompts can return `MCPInputRequiredResult` to request additional input mid-call instead of failing. With `MCPConfig(tool_request_state=MCPRequestStateConfig())`, inline tool continuations store state server-side behind single-use opaque handles bound to owner, tool name, and canonicalized arguments (`RedisRequestStateStore` shares handles across workers), and `confirm_tool_call(message, confirmation_id=...)` collects explicit form-elicitation approval. Without `tool_request_state` (and on prompt/resource continuations), `requestState` is raw untrusted client input.

To migrate legacy `2025-*` clients to `2026-07-28`:

1. Delete `initialize` / `notifications/initialized` and drop `Mcp-Session-Id` + `DELETE /mcp`.
2. Replace `/.well-known/mcp-server.json` discovery with `server/discover` and `GET /mcp` SSE with `subscriptions/listen`.
3. Use `MCPStreamableHTTPClient` (or `prepare_mcp_request` + `mcp_request_headers`), `LitestarA2A` / `agent_to_a2a` for A2A, and `litestar-security` (`ProtectedResourceConfig`) for `/.well-known/oauth-protected-resource`.

## Cross-References

- **[Litestar Channels & SSE](../../litestar/references/channels-and-sse.md)** — Channels backends for `subscription_channels` and `QueuedAgentChatController`.
- **[OAuth 2.1, Middleware & Readiness](oauth-and-middleware.md)** — `OAuthAuthConfig`, `MCPMiddleware` stack, and `validate_mcp_readiness`.
- **[Composition, Clients & CLI](composition-clients-and-cli.md)** — `mount()`, transforms, `CodeMode`, proxies, OpenAPI import, and `ClientGroup`.
- **[ACP & A2A 1.0](acp-and-a2a.md)** — `LitestarACP`, `LitestarA2A`, `BoundedInMemoryTaskStore`, and `FileUriPolicy`.
- **[advanced-patterns.md](advanced-patterns.md)** — `MCP(...)`, `Skill.from_content`, `SecurityEventSink` hooks, and protected tool request state.
- **[litestar-security](../../litestar-security/SKILL.md)** — `SecurityPlugin`, `ProtectedResourceConfig`, and `required(...)` route policies.

## Official References

- <https://github.com/cofin/litestar-mcp>
- <https://pypi.org/project/litestar-mcp/>
- <https://cofin.github.io/litestar-mcp/>
