# Stateless Protocol, `2025-*` Compatibility, and Tasks

Contents:

- [Protocol Modes and Removed Surfaces](#protocol-modes-and-removed-surfaces)
- [Host Validation, CSRF, Bounds, and Annotations](#host-validation-csrf-bounds-and-annotations)
- [Request Metadata and Client Helpers](#request-metadata-and-client-helpers)
- [Stream, Pagination, and Caching Options](#stream-pagination-and-caching-options)
- [Tasks, Skills, Completions, and Elicitation](#tasks-skills-completions-and-elicitation)
- [Migrating Clients to 2026-07-28](#migrating-clients-to-2026-07-28)

## Protocol Modes and Removed Surfaces

`SUPPORTED_PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26")`.

- **`2026-07-28` (default):** Stateless on `POST /mcp` (plus `OPTIONS`). `GET /mcp` and `DELETE /mcp` return `405`; `initialize`, `ping`, `resources/subscribe`, `resources/unsubscribe`, and `logging/setLevel` return `-32601` (`404`).
- **`2025-*` compatibility:** Supports stateful sessions (`initialize` issues `Mcp-Session-Id` in `MCPSessionStore`, `session_ttl_seconds=3600.0`), `notifications/initialized`, `ping`, `GET /mcp` SSE (`enable_get_sse=True`), `DELETE /mcp`, subscriptions, and `logging/setLevel`. `initialize`, requests carrying a `2025-*` `MCP-Protocol-Version` header, and session requests stay on `2025-*` even when `params._meta` includes `io.modelcontextprotocol/*` keys.

| Feature | `2026-07-28` | `2025-*` / Replacement |
| --- | --- | --- |
| `initialize`, `ping`, `resources/subscribe`, `logging/setLevel` | `-32601` / `404` | Supported on `2025-*` sessions |
| `Mcp-Session-Id` / `DELETE /mcp` | Omitted / `405` | `MCPSessionStore` (`404` on unknown/expired/cross-owner) |
| `GET /mcp` SSE stream | `405` (use `subscriptions/listen`) | Supported when `enable_get_sse=True` |
| `GET /.well-known/mcp-server.json` | Removed | `server/discover` |
| `MCPConfig.register_agent_card` | Removed | `LitestarA2A` / `agent_to_a2a` |
| Top-level auth module & `register_oauth_protected_resource` | Removed | `OAuthAuthConfig` or `litestar-security` `ProtectedResourceConfig` |

## Host Validation, CSRF, Bounds, and Annotations

- **`allowed_hosts` (`list[str] | None = None`):** Missing or disallowed `Host` headers return HTTP `403`.
- **Session owner isolation:** Unknown, expired, and cross-principal `Mcp-Session-Id` values all return `404`.
- **CSRF & auth precedence:** MCP and A2A routes inherit Litestar's CSRF policy; `MCPConfig.auth` overrides `route_opt["auth"]`.
- **Numeric validation:** `MCPConfig` rejects `bool`, `nan`/`inf`, and non-positive values on TTL, keepalive, timeout, page size, stream caps, and description bounds (`max_blob_bytes` and `cache_ttl_ms` require `>= 0`). `MCPTaskConfig` accepts only `executor=None | False | "in_process" | MCPTaskExecutor`.
- **Unused DI parameters omitted:** App, router, and controller dependency parameters unused by a handler are excluded from `tools/list`, `prompts/list`, and `export-tool-spec`.
- **Mounted servers and `CodeMode`:** Tools from mounted servers and `CodeMode` `execute_code` scripts execute inline on every protocol version instead of returning nested tasks.
- **`structuredContent` & `QUERY` annotations:** Plain non-error `dict` tool results emit both JSON `content` and `structuredContent`. `infer_http_method_annotations()` maps `GET`, `HEAD`, and RFC 10008 `QUERY` (and their combinations) to `readOnlyHint: True`, `destructiveHint: False`, `idempotentHint: True`; mixed safe/unsafe methods stay uninferred.

## Request Metadata and Client Helpers

Requests carry protocol version, method, and capabilities in `params._meta` and matching HTTP headers:

| Surface | Key / Header | Purpose |
| --- | --- | --- |
| `params._meta` | `io.modelcontextprotocol/protocolVersion` | `"2026-07-28"` (modern stateless; `2025-*` uses `initialize`) |
| `params._meta` | `io.modelcontextprotocol/clientCapabilities` | Capability object (`{}` when empty) |
| `params._meta` | `io.modelcontextprotocol/clientInfo` | Optional `{"name": ..., "version": ...}` |
| `params._meta` | `progressToken` | Enables `notifications/progress` SSE before final result |
| HTTP header | `MCP-Protocol-Version` / `Mcp-Method` | Must match `_meta` version and JSON-RPC `method` |
| HTTP header | `Mcp-Name` | Required for `tools/call`, `resources/read`, `prompts/get`, `tasks/*`, `skills/get`, `resources/directory/read` |
| HTTP header | `Mcp-Param-<Header>` | Required when an `x-mcp-header` tool argument is non-null |

`prepare_mcp_request` leaves non-mapping `params` or `params._meta` (including `null`) untouched so the server returns `-32602`. `MCPRequestContext.meta` exposes a deeply frozen (`MappingProxyType` / `tuple`) snapshot on `tools/call` (`None` on `QueueTaskExecutor` workers).

```python
from litestar_mcp.mcp.client import (
    MCPStreamableHTTPClient,
    mcp_request_headers,
    prepare_mcp_request,
)

raw = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "tools/call",
    "params": {"name": "lookup_product", "arguments": {"sku": "sku-1"}},
}
prepared = prepare_mcp_request(raw)
headers = mcp_request_headers(prepared)


async def call_remote_mcp() -> object:
    async with MCPStreamableHTTPClient("https://api.example.com/mcp") as client:
        await client.list_tools()
        return await client.call_tool("lookup_product", {"sku": "sku-1"})
```

## Stream, Pagination, and Caching Options

| `MCPConfig` Option | Default | Purpose |
| --- | --- | --- |
| `subscription_max_streams` | `10000` | Server-wide concurrent SSE cap |
| `max_subscriptions_per_session` | `1024` | Per-session subscription cap |
| `subscription_keepalive_seconds` | `15.0` | SSE keepalive interval |
| `stream_queue_capacity` | `256` | Buffered progress notifications per stream |
| `stream_cleanup_timeout` | `5.0` | Cooperative producer cleanup timeout |
| `subscription_channels` / `subscription_authorizer` | `None` | Channels fan-out backend and `(request, uri) -> bool` gate |
| `enable_get_sse` / `session_ttl_seconds` | `True` / `3600.0` | `2025-*` `GET` SSE and session TTL |
| `list_page_size` / `max_blob_bytes` | `100` / `25 * 1024 * 1024` | Cursor page size and inline base64 cap (`None` disables) |
| `logging` / `default_log_level` | `True` / `"info"` | `capabilities.logging` and initial RFC 5424 level |
| `cache_ttl_ms` / `cache_scope` | `0` / `"private"` | Cache TTL (ms) and scope (`"private"` vs `"public"`) |
| `tool_request_state` | `None` | `MCPRequestStateConfig` for single-use continuation handles |

Cacheable methods: `server/discover`, `tools/list`, `resources/list`, `resources/templates/list`, `resources/read`, `prompts/list`, `skills/list`, `skills/get`. Never set `cache_scope="public"` on responses derived from `request.user` or `request.auth`.

## Tasks, Skills, Completions, and Elicitation

- **Tasks (`MCPTaskConfig`):** Fields include `store`, `default_ttl_ms`, `max_ttl_ms`, `poll_interval_ms`, `status_callback`, `executor`, and `max_tasks_per_owner=1024`. Without a `QueuePlugin.task_dependency_provider`, `QueueTaskExecutor` is auto-wired unless `tasks=False` or `executor="in_process"` / `False`. With `task_dependency_provider`, implicit `tasks=None` stays disabled with a warning and explicit `tasks=True` / `MCPTaskConfig()` raises `ImproperlyConfiguredException`.
- **`2025-11-25` task wire format** (`2026-07-28` payloads are unchanged):
  - `tools/list` emits `execution.taskSupport` for `"optional"` and `"required"` tools when tasks are enabled.
  - `tools/call` wraps the task inside `task` only when the call supplies a `task` parameter or declares `io.modelcontextprotocol/tasks`.
  - `tasks/get` and `tasks/list` use `ttl` and `pollInterval`. `tasks/result` waits until completion (`MCPStreamableHTTPClient` and the stdio bridge wait without a read timeout).
  - Tool results with `isError` become task state `failed`. `task.ttl` sets lifetime capped by `MCPTaskConfig.max_ttl_ms`.
  - `tasks/cancel` returns the cancelled task (or `-32602` if already finished) and cancels tasks even before their runner attaches.
  - Calling a `"required"` tool without `task`, or sending `task` to an unsupported tool on `2025-11-25`, returns `-32601`.
- **Skills (`MCPSkillsConfig`, `SkillSource`, `FilesystemSkillSource`):** `SkillCatalog.from_config` loads `paths` (honoring `exclude_skills`) then async `sources`, advertises `io.modelcontextprotocol/skills`, and checks SHA-256 digests on `resources/read`.
- **Completions (`litestar_mcp.mcp.completions`):** `@mcp_completion` / `@mcp.completion`, `CompletionRegistry`, `CompletionResult` (capped at 100 items).
- **Elicitation (`litestar_mcp.mcp.elicitation`):** `Annotated[T, Elicit(...)]`, `Annotated[T, Resolve(fn)]`, `confirm_tool_call(...)`, and `MCPInputRequiredResult`. With `tool_request_state=MCPRequestStateConfig()`, inline tool continuations store opaque single-use handles server-side bound to owner, tool, and canonicalized arguments.
- **Versioning, SSE, & AsyncAPI:** `MCPOptKeys` exposes `version`, `tool_version`, `resource_version`, and `prompt_version`. `SubscriptionManager` (`MCP_SUBSCRIPTION_BROKER_CHANNEL`) supports loop-safe sync `start()`. `litestar_mcp.core.typing` exposes `ASYNCAPI_INSTALLED` and `ASYNCAPI_OPT_KEY`.

## Migrating Clients to 2026-07-28

1. Drop `initialize`, `notifications/initialized`, `Mcp-Session-Id`, and `DELETE /mcp`.
2. Replace `/.well-known/mcp-server.json` with `server/discover` and `GET /mcp` SSE with `subscriptions/listen`.
3. Use `MCPStreamableHTTPClient` (or `prepare_mcp_request` + `mcp_request_headers`), `LitestarA2A` / `agent_to_a2a` for A2A, and `litestar-security` `ProtectedResourceConfig` for `/.well-known/oauth-protected-resource`.
