"""Upstream contract tests for litestar-mcp."""

import asyncio
import inspect
import time
from collections.abc import Sequence
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Annotated, Any, cast

import httpx2
import msgspec
import pytest
from litestar import Controller, Litestar, Router, get, post
from litestar.di import Provide
from litestar.enums import ScopeType
from litestar.middleware import ASGIMiddleware
from litestar.params import HeaderParameter, PathParameter, QueryParameter
from litestar.routes import HTTPRoute
from litestar.testing import AsyncTestClient, RequestFactory
from litestar.types import ASGIApp, Receive, Scope, Send
from litestar_mcp import (
    A2UI_EXTENSION,
    A2UI_MIME_TYPE,
    MCP,
    SUPPORTED_PROTOCOL_VERSIONS,
    A2AConfig,
    A2UIConfig,
    ACPConfig,
    ClientGroup,
    CodeMode,
    CodeModeConfig,
    CompletionRegistry,
    CompletionResult,
    Elicit,
    FilesystemSkillSource,
    HeaderForwardingPolicy,
    IntrospectionTokenVerifier,
    JWTVerifier,
    LegacySSEClientTransport,
    LitestarA2A,
    LitestarACP,
    LitestarMCP,
    LocalProvider,
    LoggingMiddleware,
    MCPConfig,
    MCPInputRequiredResult,
    MCPMiddleware,
    MCPOptKeys,
    MCPRequestStateConfig,
    MCPSkillsConfig,
    MCPStdioContext,
    MCPTaskConfig,
    OAuthAuthConfig,
    OAuthClientConfig,
    OAuthClientProvider,
    OAuthMetadataConfig,
    OAuthProxyConfig,
    OpenAPIImportConfig,
    OpenAPIProvider,
    OutboundURLPolicy,
    PromptMessage,
    ProxyProvider,
    RateLimitingMiddleware,
    RedisRequestStateStore,
    RequestStateRecord,
    Resolve,
    ResponseCachingMiddleware,
    RetryMiddleware,
    Skill,
    SkillController,
    SkillFile,
    SkillSource,
    StaticTokenVerifier,
    StdioClientTransport,
    StreamableHTTPTransport,
    TelemetryMiddleware,
    TimingMiddleware,
    TokenInfoVerifier,
    Tool,
    ToolTransform,
    UISurface,
    VersionFilter,
    Visibility,
    a2ui_tool_meta,
    a2ui_tool_result,
    confirm_tool_call,
    create_proxy,
    export_aistudio_project,
    get_mcp_request_context,
    load_client_group,
    load_mcp_servers_config,
    mcp_completion,
    mcp_prompt,
    mcp_resource,
    mcp_tool,
    prompt,
    tool,
    validate_mcp_readiness,
)
from litestar_mcp.a2a import (
    A2AA2UIConfig,
    BoundedInMemoryTaskStore,
    FileUriPolicy,
    build_a2a_plugins,
)
from litestar_mcp.acp import (
    ACP_PROTOCOL_VERSION,
    ACPMCPServerPolicy,
    ACPProxyConfig,
    run_acp_bridge,
    run_acp_stdio,
    run_acp_ws_bridge,
)
from litestar_mcp.acp.cli import acp_group
from litestar_mcp.agent import (
    FINISH_TASK_TOOL_NAME,
    Agent,
    AgentGroup,
    AgentRuntime,
    BufferedSessionStore,
    ClassifierNode,
    ContentPart,
    DynamicWorkflow,
    FallbackModelProvider,
    GenerationOptions,
    GoogleGenAIClient,
    JoinNode,
    LocalEnvironment,
    MemorySessionStore,
    MockModelClient,
    ModelCapabilities,
    ModelDelta,
    RequestInput,
    RetryConfig,
    ServiceTier,
    ToolNode,
    TurnBudget,
    TurnRequest,
    WorkflowContext,
    WorkflowEngine,
    a2a_to_tools,
    agent_to_a2a,
    agent_to_mcp,
    mcp_to_tools,
    workflow_to_mcp,
)
from litestar_mcp.agent import providers as agent_providers
from litestar_mcp.agent.bridges.acp import acp_to_a2a, acp_to_tools, agent_to_acp  # pyright: ignore[reportUnknownVariableType]
from litestar_mcp.agent.classifiers import (
    Binary,
    Choice,
    ClassifierResponse,
    GeminiDecisionsClassifier,
    LlmClassifier,
    OpenAIDecisionsClassifier,
    RefusalAnswer,
    Score,
    TypesafeDecisionsClassifier,
)
from litestar_mcp.agent.hooks import (
    ClassifierToolGate,
    CompactionHook,
    ContextFilterHook,
    ModelConsultTool,
    OutputScreeningHook,
    ReflectAndRetryHook,
    ToolCallIntegrityHook,
)
from litestar_mcp.agent.spec import TRANSFER_TOOL_NAME
from litestar_mcp.core.observability import SpanManager, TelemetryConfig
from litestar_mcp.core.schema_builder import generate_schema_for_handler
from litestar_mcp.core.sse import MCP_SUBSCRIPTION_BROKER_CHANNEL, SubscriptionManager
from litestar_mcp.core.tools import ToolArgumentError
from litestar_mcp.core.typing import ASYNCAPI_INSTALLED, ASYNCAPI_OPT_KEY
from litestar_mcp.mcp import skills as skills_module
from litestar_mcp.mcp.auth import (
    MCPOAuthMiddleware,
    OAuthProxyService,
    github_oauth_provider,
    google_oauth_provider,
    oidc_provider,
)
from litestar_mcp.mcp.auth import TokenInfoVerifier as AuthTokenInfoVerifier
from litestar_mcp.mcp.cli import mcp_group
from litestar_mcp.mcp.client import MCPStreamableHTTPClient, mcp_request_headers, prepare_mcp_request
from litestar_mcp.mcp.executor import execute_tool
from litestar_mcp.mcp.middleware import ErrorHandlingMiddleware
from litestar_mcp.mcp.openapi_import import import_openapi
from litestar_mcp.mcp.providers import ScopedProvider
from litestar_mcp.mcp.registry import infer_http_method_annotations
from litestar_mcp.mcp.skills import SKILL_URI_PREFIX, SkillCatalog, load_skill_from_markdown
from litestar_mcp.mcp.transports import LitestarStoreOAuthTokenStorage, MemoryOAuthTokenStorage
from litestar_mcp.mcp.ui.aistudio import inspect_app_for_aistudio
from litestar_mcp.mcp.ui.builder import Button, CallMcpToolAction, Card, Text, register_dual_ui_surface
from litestar_mcp.queues import DurableWorkflowEngine, QueuedAgentChatController, agent_turn_channel
from litestar_mcp.utils import validate_tool_descriptions
from litestar_mcp.utils.handler_signature import (
    get_advertised_handler_parameters,
    parameter_aliases,
    resolve_tool_argument_aliases,
)
from litestar_security import required


class _InMemorySkillSource:
    """Async request-aware skill source used for contract checks."""

    def __init__(self, skills: Sequence[Skill]) -> None:
        self._by_name = {skill.name: skill for skill in skills}

    async def list_skills(self, request: Any, /) -> Sequence[Skill]:
        _ = request
        return tuple(self._by_name.values())

    async def get_skill(self, request: Any, name: str, /) -> Skill | None:
        _ = request
        return self._by_name.get(name)

    async def read_file(self, request: Any, skill: Skill, file: SkillFile, /) -> bytes:
        _ = (request, skill)
        return file.content or b""


class _CustomInjectMarker:
    """Custom injection marker exercising DI parameter exclusion."""

    __inject_marker__ = True


class _FakeRedisClient:
    """Minimal async Redis 6.2+ client implementing set and getdel."""

    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    async def set(self, name: str, value: bytes, *, ex: int, nx: bool) -> bool:
        _ = ex
        if nx and name in self._data:
            return False
        self._data[name] = value
        return True

    async def getdel(self, name: str) -> bytes | None:
        return self._data.pop(name, None)


class _StaticUserMiddleware(ASGIMiddleware):
    """Populate a fixed principal on HTTP requests for contract checks."""

    scopes = (ScopeType.HTTP,)

    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        if scope["type"] == ScopeType.HTTP:
            scope["user"] = {"user_id": "alice"}
            scope["auth"] = {"sub": "alice"}
        await next_app(scope, receive, send)


class _NestedFilter(msgspec.Struct):
    """Nested filter payload exercising standalone JSON-body tool dispatch."""

    tag: str
    limit: int = 10


def test_mcp_config_defaults_and_validation() -> None:
    """Verify MCPConfig defaults, validation bounds, and retired attribute removal."""
    assert "2025-11-25" in SUPPORTED_PROTOCOL_VERSIONS
    assert "2026-07-28" in SUPPORTED_PROTOCOL_VERSIONS

    config = MCPConfig()
    assert config.base_path == "/mcp"
    assert config.include_in_schema is False
    assert config.max_blob_bytes == 25 * 1024 * 1024
    assert config.cache_ttl_ms == 0
    assert config.cache_scope == "private"
    assert config.subscription_max_streams == 10000
    assert config.max_subscriptions_per_session == 1024
    assert config.subscription_keepalive_seconds == 15.0
    assert config.stream_queue_capacity == 256
    assert config.stream_cleanup_timeout == 5.0
    assert config.list_page_size == 100
    assert config.allowed_hosts is None
    assert not hasattr(config, "register_oauth_protected_resource")
    assert not hasattr(config, "register_agent_card")
    assert not hasattr(skills_module, "SKILL_FILE_NAME")
    assert A2AConfig().tenant_header == "X-A2A-Tenant"

    with pytest.raises(ValueError, match="session_ttl_seconds"):
        MCPConfig(session_ttl_seconds=True)
    with pytest.raises(ValueError, match="subscription_keepalive_seconds"):
        MCPConfig(subscription_keepalive_seconds=float("nan"))
    with pytest.raises(ValueError, match="max_subscriptions_per_session"):
        MCPConfig(max_subscriptions_per_session=False)
    with pytest.raises(ValueError, match="allowed_hosts"):
        MCPConfig(allowed_hosts=[" "])

    opt_keys = MCPOptKeys()
    assert (opt_keys.tool, opt_keys.resource, opt_keys.prompt) == ("mcp_tool", "mcp_resource", "mcp_prompt")
    assert (opt_keys.version, opt_keys.tool_version) == ("mcp_version", "mcp_tool_version")
    assert {"version", "task_support", "task_input_before_start", "scopes"} <= set(
        inspect.signature(mcp_tool).parameters
    )
    assert "version" in inspect.signature(mcp_resource).parameters
    assert "version" in inspect.signature(mcp_prompt).parameters
    assert inspect.signature(MCP.run).parameters["transport"].default == "streamable-http"


def test_mcp_skills_and_di_contract() -> None:
    """Verify MCPSkillsConfig, Skill.from_content, SkillController, wire aliases, and ToolArgumentError."""
    assert SKILL_URI_PREFIX == "skill://"
    fs_source = FilesystemSkillSource([Path("skills")])
    assert isinstance(fs_source, SkillSource)

    built = Skill.build(
        "dynamic-playbook",
        "Dynamic operational playbook.",
        "# Playbook\nFollow the checklist.\n",
        files={"references/guide.md": "Step 1: Verify."},
    )
    from_content = Skill.from_content(
        "---\nname: inline-playbook\ndescription: Inline skill.\n---\n# Inline\nBody.\n",
        files={"references/guide.md": "Guide text"},
    )
    assert built.uri == "skill://dynamic-playbook/SKILL.md"
    assert from_content.uri == "skill://inline-playbook/SKILL.md"
    with pytest.raises(ValueError, match="YAML aliases"):
        Skill.from_content("---\nname: &alias_name inline\ndescription: *alias_name\n---\n# Body\n")

    skills_config = MCPSkillsConfig(paths=[Path("skills")], sources=[_InMemorySkillSource([built])])
    assert skills_config.exclude_skills == frozenset()
    catalog = SkillCatalog.from_config(skills_config)
    dummy_request = RequestFactory().get("/")

    async def _verify_catalog() -> None:
        file_match = await catalog.get_file(dummy_request, "skill://dynamic-playbook/references/guide.md")
        assert file_match is not None
        assert await catalog.read_file(dummy_request, file_match) == b"Step 1: Verify."

    asyncio.run(_verify_catalog())

    @get("/items", mcp_tool="filter_items", sync_to_thread=False)
    def filter_items(
        category_name_in: Annotated[list[str] | None, QueryParameter(name="categoryNameIn")] = None,
        trace_id: Annotated[str | None, HeaderParameter(name="X-Trace-Id")] = None,
    ) -> dict[str, Any]:
        return {"category_name_in": category_name_in, "trace_id": trace_id}

    class NotesController(Controller):
        path = "/notes"

        @get("/{note_id:int}", mcp_tool="get_note", sync_to_thread=False)
        def get_note(self, note_id: Annotated[int, PathParameter()]) -> dict[str, int]:
            return {"id": note_id}

    async def provide_prefix() -> str:
        return "ord"

    class OrdersSkillController(SkillController):
        name = "orders"
        description = "Order lookup skill."
        dependencies = {"prefix": Provide(provide_prefix)}

        async def _search(self, query: str, prefix: str) -> dict[str, str]:
            return {"matched": f"{prefix}:{query}"}

        search = tool(name="search", description="Search orders.")(_search)

        @prompt(description="Summarize an order.")
        async def summarize(self, order_id: str) -> list[PromptMessage]:
            return [PromptMessage.user(f"Summarize {order_id}")]

    plugin = LitestarMCP()
    app = Litestar(
        route_handlers=[filter_items, NotesController, Router(path="/v1", route_handlers=[OrdersSkillController])],
        plugins=[plugin],
    )
    plugin.on_startup(app)

    schema = generate_schema_for_handler(plugin.discovered_tools["filter_items"])
    assert "categoryNameIn" in schema["properties"]
    assert parameter_aliases(plugin.discovered_tools["filter_items"]) == {"categoryNameIn": "category_name_in"}
    advertised = get_advertised_handler_parameters(plugin.discovered_tools["filter_items"])
    resolved, _, legacy = resolve_tool_argument_aliases(
        {"category_name_in": ["legacy"], "categoryNameIn": ["wire"]},
        advertised,
    )
    assert resolved["categoryNameIn"] == ["wire"]
    assert legacy == {"category_name_in": "categoryNameIn"}
    assert "orders/summarize" in plugin.discovered_prompts
    assert asyncio.run(execute_tool(plugin.discovered_tools["search"], app, {"query": "widget"}, request=None)) == {
        "matched": "ord:widget"
    }

    async def _inspect(resource_id: str, svc: Annotated[str, _CustomInjectMarker()]) -> dict[str, str]:
        return {"svc": svc, "resource_id": resource_id}

    inspect_tool: Tool = tool(name="inspect", description="Inspect resource.")(_inspect)
    assert "svc" not in inspect_tool.input_schema["properties"]
    assert asyncio.run(inspect_tool.execute({"resource_id": "r-1"}, resolved_dependencies={"svc": "beta"})) == {
        "svc": "beta",
        "resource_id": "r-1",
    }
    with pytest.raises(ToolArgumentError, match="unexpected injected parameter"):
        asyncio.run(inspect_tool.execute({"resource_id": "r-1", "svc": "bad"}))


@pytest.mark.parametrize(
    ("http_methods", "expected"),
    [
        (["QUERY"], {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}),
        (["GET", "HEAD", "QUERY"], {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}),
        (["GET", "POST"], {}),
        (["DELETE"], {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}),
    ],
)
def test_infer_http_method_annotations_and_prepare_request(
    http_methods: list[str],
    expected: dict[str, bool],
) -> None:
    """Verify RFC 10008 QUERY annotation inference and malformed request preservation."""
    assert infer_http_method_annotations(cast("Any", SimpleNamespace(http_methods=set(http_methods)))) == expected
    malformed = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": None}}
    assert prepare_mcp_request(malformed) == malformed


@pytest.mark.anyio
async def test_host_validation_unused_di_omission_and_2025_task_support() -> None:
    """Verify allowed_hosts 403, structuredContent, unused dep omission, and 2025-11-25 execution.taskSupport."""

    async def provide_unused() -> str:
        return "unused"

    @post("/ping", mcp_tool="ping_tool", sync_to_thread=False)
    def ping_tool(message: Annotated[str, QueryParameter()]) -> dict[str, str]:
        return {"echo": message}

    @post("/long")
    @mcp_tool(name="long_tool", description="Run async task.", task_support="optional")
    async def long_tool(item: Annotated[str, QueryParameter()]) -> dict[str, str]:
        return {"item": item}

    app = Litestar(
        route_handlers=[ping_tool, long_tool],
        dependencies={"unused_dep": Provide(provide_unused)},
        plugins=[LitestarMCP(MCPConfig(allowed_hosts=["allowed.example.com"], tasks=True))],
    )
    call_payload = prepare_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "ping_tool", "arguments": {"message": "hi"}},
        }
    )
    headers = mcp_request_headers(call_payload)

    async with AsyncTestClient(app=app, raise_server_exceptions=True) as client:
        assert (
            await client.post("/mcp", json=call_payload, headers={**headers, "Host": "blocked.example.com"})
        ).status_code == 403
        accepted = await client.post("/mcp", json=call_payload, headers={**headers, "Host": "allowed.example.com"})
        assert accepted.status_code == 200
        assert accepted.json()["result"]["structuredContent"] == {"echo": "hi"}

        init_resp = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {"extensions": {"io.modelcontextprotocol/tasks": {}}},
                    "clientInfo": {"name": "test", "version": "1.0"},
                    "_meta": {"io.modelcontextprotocol/clientInfo": {"name": "test"}},
                },
            },
            headers={"Host": "allowed.example.com"},
        )
        assert init_resp.status_code == 200
        session_id = init_resp.headers["Mcp-Session-Id"]
        assert init_resp.json()["result"]["protocolVersion"] == "2025-11-25"

        list_resp = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
            headers={
                "Host": "allowed.example.com",
                "MCP-Protocol-Version": "2025-11-25",
                "Mcp-Session-Id": session_id,
            },
        )
        assert list_resp.status_code == 200
        tools_by_name = {entry["name"]: entry for entry in list_resp.json()["result"]["tools"]}
        assert "unused_dep" not in tools_by_name["ping_tool"]["inputSchema"]["properties"]
        assert tools_by_name["long_tool"]["execution"]["taskSupport"] == "optional"


@pytest.mark.anyio
async def test_request_state_confirm_tool_call_and_standalone_dispatch() -> None:
    """Verify RedisRequestStateStore, confirm_tool_call handles, frozen meta, and standalone JSON-body dispatch."""
    state_store = RedisRequestStateStore(_FakeRedisClient())
    with pytest.raises(ValueError, match="32 bytes"):
        MCPRequestStateConfig(secret=b"short")
    with pytest.raises(ValueError, match="shared request-state store"):
        MCPRequestStateConfig(store=state_store, namespace="app")

    record = RequestStateRecord(
        expires_at=time.time() + 60.0,
        state="saved",
        requests={"confirmation": {"method": "elicitation/create"}},
        confirmation_id="publish-report",
    )
    await state_store.issue("state:1", record, 60)
    assert await state_store.consume("state:1") == record
    assert await state_store.consume("state:1") is None

    with pytest.raises(ValueError, match="executor"):
        MCPTaskConfig(executor=cast("Any", "unknown"))
    assert MCPTaskConfig(executor="in_process").executor is None
    assert {"max_ttl_ms", "poll_interval_ms", "max_tasks_per_owner"} <= set(MCPTaskConfig.__dataclass_fields__)

    @post("/reports/publish", mcp_tool="publish_report")
    async def publish_report(report_id: Annotated[str, QueryParameter()]) -> MCPInputRequiredResult | dict[str, Any]:
        ctx = get_mcp_request_context()
        assert isinstance(ctx.meta, MappingProxyType)
        assert isinstance(ctx.meta["trace"]["tags"], tuple)
        if challenge := confirm_tool_call("Publish?", confirmation_id=f"publish:{report_id}"):
            return challenge
        return {"published": report_id}

    app = Litestar(
        route_handlers=[publish_report],
        middleware=[_StaticUserMiddleware()],
        plugins=[LitestarMCP(MCPConfig(tool_request_state=MCPRequestStateConfig()))],
    )
    base_params: dict[str, Any] = {
        "name": "publish_report",
        "arguments": {"report_id": "r-1"},
        "_meta": {"trace": {"tags": ["a", "b"]}},
    }
    first_payload = prepare_mcp_request(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": base_params},
        capabilities={"elicitation": {"form": {}}},
    )
    async with AsyncTestClient(app=app, raise_server_exceptions=True) as client:
        first = await client.post("/mcp", json=first_payload, headers=mcp_request_headers(first_payload))
        handle = first.json()["result"]["requestState"]
        retry_payload = prepare_mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    **base_params,
                    "requestState": handle,
                    "inputResponses": {"confirmation": {"action": "accept", "content": {"confirm": True}}},
                },
            },
            capabilities={"elicitation": {"form": {}}},
        )
        second = await client.post("/mcp", json=retry_payload, headers=mcp_request_headers(retry_payload))
        assert second.json()["result"]["structuredContent"] == {"published": "r-1"}
        replay = await client.post("/mcp", json=retry_payload, headers=mcp_request_headers(retry_payload))
        assert replay.json()["error"]["code"] == -32602

    standalone: Any = MCP("typed-standalone")

    async def search_nested(filters: _NestedFilter, labels: list[str] | None = None) -> dict[str, Any]:
        return {"tag": filters.tag, "limit": filters.limit, "labels": labels}

    standalone.tool(name="search_nested")(search_nested)
    payload = prepare_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_nested", "arguments": {"filters": {"tag": "ops", "limit": 5}, "labels": []}},
        }
    )
    async with AsyncTestClient(app=standalone.app, raise_server_exceptions=True) as client:
        response = await client.post("/mcp", json=payload, headers=mcp_request_headers(payload))
        assert response.json()["result"]["structuredContent"] == {"tag": "ops", "limit": 5, "labels": []}


def test_mcp_oauth_tokeninfo_a2a_telemetry_and_auth_precedence() -> None:
    """Verify 0.26.0 TokenInfoVerifier, A2AConfig.telemetry, build_a2a_plugins, and auth precedence."""
    assert TokenInfoVerifier is AuthTokenInfoVerifier
    sig = inspect.signature(TokenInfoVerifier.__init__)
    assert sig.parameters["url"].default == "https://oauth2.googleapis.com/tokeninfo"
    assert sig.parameters["use_bearer_header"].default is False
    assert sig.parameters["allow_insecure_http"].default is False
    assert sig.parameters["allow_private_networks"].default is False
    assert {"audience", "issuer", "require_verified_email", "cache_ttl_seconds", "cache_max_entries"} <= set(
        sig.parameters
    )

    assert "telemetry" in A2AConfig.__dataclass_fields__
    assert A2AConfig(telemetry=TelemetryConfig(enable_spans=False)).telemetry == TelemetryConfig(enable_spans=False)
    assert "telemetry" in inspect.signature(agent_to_a2a).parameters
    assert "telemetry" in inspect.signature(acp_to_a2a).parameters
    assert build_a2a_plugins(TelemetryConfig(enable_spans=False)) is None

    primary_auth = required("primary")
    mcp_plugin = LitestarMCP(MCPConfig(auth=primary_auth, route_opt={"auth": required("fallback")}))
    a2a_plugin = agent_to_a2a(
        Agent(name="policy_agent", instructions="Check policies."),
        path="/a2a",
        base_url="https://api.example.com",
        telemetry=TelemetryConfig(enable_spans=False),
    )
    app = Litestar(route_handlers=[], plugins=[mcp_plugin, a2a_plugin])
    mcp_handlers = [
        handler
        for route in app.routes
        if isinstance(route, HTTPRoute) and route.path == "/mcp"
        for handler in route.route_handlers
        if getattr(handler, "name", None) in {"mcp_jsonrpc", "mcp_get", "mcp_delete"}
    ]
    assert len(mcp_handlers) == 3
    assert all(handler.opt["auth"] == primary_auth for handler in mcp_handlers)
    assert all("exclude_from_csrf" not in handler.opt for handler in mcp_handlers)


def test_agent_providers_classifiers_workflows_and_ecosystem_surfaces() -> None:
    """Verify agent runtime, 0.25.1 classifier/provider error fields, hooks, ACP, A2UI, composition, and CLI."""
    assert inspect.signature(GoogleGenAIClient.__init__).parameters["model"].default == "gemini-4-hydrogen"
    assert inspect.signature(agent_providers.GoogleProvider.__init__).parameters["model"].default == "gemini-4-hydrogen"
    assert (
        inspect.signature(agent_providers.AnthropicProvider.__init__).parameters["model"].default == "claude-sonnet-5-5"
    )
    assert (
        inspect.signature(agent_providers.BedrockProvider.__init__).parameters["model"].default
        == "global.anthropic.claude-sonnet-5-5"
    )
    assert inspect.signature(agent_providers.OpenAIProvider.__init__).parameters["model"].default == "gpt-6.2-sol"
    assert (
        inspect.signature(agent_providers.OpenRouterProvider.__init__).parameters["model"].default
        == "google/gemini-4-hydrogen"
    )
    assert inspect.signature(agent_providers.OllamaProvider.__init__).parameters["model"].default == "gemma4"
    assert inspect.signature(GeminiDecisionsClassifier.__init__).parameters["model"].default == "gemini-decision-2"
    assert inspect.signature(OpenAIDecisionsClassifier.__init__).parameters["model"].default == "gpt-6-luna"
    assert inspect.signature(TypesafeDecisionsClassifier.__init__).parameters["model"].default == "jev-latest"

    assert {"thought_tokens", "finish_reason"} <= set(ClassifierResponse.__struct_fields__)
    stream_err = agent_providers.ProviderStreamError("truncated", finish_reason="MAX_TOKENS")
    assert stream_err.finish_reason == "MAX_TOKENS"
    assert isinstance(agent_providers.ProviderTransport()._timeout, httpx2.Timeout)  # pyright: ignore[reportPrivateUsage]

    specialist = Agent(name="billing", instructions="Handle billing.")
    coordinator = Agent(name="triage", instructions="Delegate.")
    group = AgentGroup(coordinator=coordinator, specialists=(specialist,))
    runtime = AgentRuntime(
        group,
        default_model=MockModelClient(
            responses=[
                [
                    ModelDelta(
                        event_type="tool_call",
                        call_id="c1",
                        tool_name=TRANSFER_TOOL_NAME,
                        arguments={"target_agent": "billing"},
                    )
                ],
                [ModelDelta(event_type="delta", text="Done.")],
            ]
        ),
        budget=TurnBudget(max_turns=5, max_tool_calls=10, timeout_seconds=30.0),
        sessions=MemorySessionStore(),
    )
    turn = asyncio.run(runtime.run_turn(TurnRequest(user_message="Refund", session_id="s1")))
    assert turn.agent_name == "billing"
    assert turn.output == "Done."

    def _ingest_handler(ctx: Any) -> Any:
        return asyncio.sleep(0, result=ctx.state["x"])

    workflow = DynamicWorkflow(name="wf")
    workflow.add_node("ingest", handler=_ingest_handler)
    wf_ctx = asyncio.run(WorkflowEngine(default_runtime=runtime).execute_run(workflow, {"x": "ok"}))
    assert wf_ctx.node_outputs["ingest"] == "ok"

    assert isinstance(agent_to_mcp(specialist, path="/mcp"), LitestarMCP)
    assert callable(mcp_to_tools)
    assert QueuedAgentChatController.allow_client_dynamic_context is False
    assert agent_turn_channel("t-1", owner="alice") == "litestar_mcp:agent:alice:t-1"
    assert SpanManager(TelemetryConfig(enable_spans=False)).is_enabled is False
    assert ACP_PROTOCOL_VERSION == 1
    assert A2UI_EXTENSION == "org.a2ui/ui"
    assert A2UI_MIME_TYPE == "application/a2ui+json"
    assert UISurface(
        "health",
        root=Card(
            id="c1",
            title="Health",
            children=(
                Text(id="t1", text="OK"),
                Button(id="b1", label="Refresh", action=CallMcpToolAction(name="ping")),
            ),
        ),
    ).to_a2ui_messages()

    mcp_commands = set(cast("dict[str, Any]", getattr(mcp_group, "commands", {})).keys())
    assert {
        "bridge",
        "dev",
        "export-aistudio",
        "export-tool-spec",
        "inspect",
        "install",
        "list-resources",
        "list-skills",
        "list-tools",
        "run",
        "stdio",
        "validate",
    } <= mcp_commands
    assert {"bridge", "stdio"} <= set(cast("dict[str, Any]", getattr(acp_group, "commands", {})).keys())

    for exported_sym in (  # pyright: ignore[reportUnknownVariableType]
        A2AA2UIConfig,
        A2UIConfig,
        ACPConfig,
        ACPMCPServerPolicy,
        ACPProxyConfig,
        Binary,
        BoundedInMemoryTaskStore,
        BufferedSessionStore,
        Choice,
        ClassifierNode,
        ClassifierToolGate,
        ClientGroup,
        CodeMode,
        CodeModeConfig,
        CompactionHook,
        CompletionRegistry,
        CompletionResult,
        ContentPart,
        ContextFilterHook,
        DurableWorkflowEngine,
        Elicit,
        ErrorHandlingMiddleware,
        FallbackModelProvider,
        FileUriPolicy,
        FINISH_TASK_TOOL_NAME,
        GenerationOptions,
        HeaderForwardingPolicy,
        IntrospectionTokenVerifier,
        JoinNode,
        JWTVerifier,
        LegacySSEClientTransport,
        LitestarA2A,
        LitestarACP,
        LitestarStoreOAuthTokenStorage,
        LlmClassifier,
        LocalEnvironment,
        LocalProvider,
        LoggingMiddleware,
        MCPMiddleware,
        MCPOAuthMiddleware,
        MCPStdioContext,
        MCPStreamableHTTPClient,
        MCP_SUBSCRIPTION_BROKER_CHANNEL,
        MemoryOAuthTokenStorage,
        ModelCapabilities,
        ModelConsultTool,
        OAuthAuthConfig,
        OAuthClientConfig,
        OAuthClientProvider,
        OAuthMetadataConfig,
        OAuthProxyConfig,
        OAuthProxyService,
        OpenAPIImportConfig,
        OpenAPIProvider,
        OutboundURLPolicy,
        OutputScreeningHook,
        ProxyProvider,
        RateLimitingMiddleware,
        ReflectAndRetryHook,
        RefusalAnswer,
        RequestInput,
        Resolve,
        ResponseCachingMiddleware,
        RetryConfig,
        RetryMiddleware,
        ScopedProvider,
        Score,
        ServiceTier,
        StaticTokenVerifier,
        StdioClientTransport,
        StreamableHTTPTransport,
        SubscriptionManager,
        TelemetryMiddleware,
        TimingMiddleware,
        ToolCallIntegrityHook,
        ToolNode,
        ToolTransform,
        VersionFilter,
        Visibility,
        WorkflowContext,
        a2a_to_tools,
        a2ui_tool_meta,
        a2ui_tool_result,
        acp_to_tools,
        agent_to_acp,
        create_proxy,
        export_aistudio_project,
        github_oauth_provider,
        google_oauth_provider,
        import_openapi,
        inspect_app_for_aistudio,
        load_client_group,
        load_mcp_servers_config,
        load_skill_from_markdown,
        mcp_completion,
        oidc_provider,
        register_dual_ui_surface,
        run_acp_bridge,
        run_acp_stdio,
        run_acp_ws_bridge,
        validate_mcp_readiness,
        workflow_to_mcp,
    ):
        assert exported_sym is not None
    assert isinstance(ASYNCAPI_INSTALLED, bool)
    assert isinstance(ASYNCAPI_OPT_KEY, str)

    violations = validate_tool_descriptions(
        [
            {
                "name": "nested_tool",
                "description": "Valid.",
                "inputSchema": {
                    "type": "object",
                    "description": "Root exempt " * 20,
                    "properties": {
                        "nested": {"anyOf": [{"type": "string", "description": "x" * 20}, {"type": "null"}]}
                    },
                },
            }
        ],
        max_param_description_length=10,
    )
    assert len(violations) == 1
