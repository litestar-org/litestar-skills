"""Upstream contract tests for litestar-mcp 0.25.0."""

import asyncio
import inspect
import time
from collections.abc import Sequence
from importlib.metadata import version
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
from litestar.params import CookieParameter, HeaderParameter, PathParameter, QueryParameter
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
    AfterToolCallHook,
    BeforeToolCallHook,
    BridgeConnectionError,
    BridgeMessageTooLargeError,
    ClientGroup,
    CodeMode,
    CodeModeConfig,
    CompletionRegistry,
    CompletionResult,
    Elicit,
    ElicitationDeclinedError,
    ElicitationResponse,
    ErrorHandlingMiddleware,
    FilesystemSkillSource,
    HeaderForwardingPolicy,
    IntrospectionTokenVerifier,
    JWTVerifier,
    LegacySSEClientTransport,
    LitestarA2A,
    LitestarMCP,
    LitestarMCPError,
    LocalProvider,
    LoggingMiddleware,
    MCPBlobResource,
    MCPConfig,
    MCPController,
    MCPInputRequiredResult,
    MCPMiddleware,
    MCPOptKeys,
    MCPRequestContext,
    MCPRequestStateConfig,
    MCPRequestStateStore,
    MCPResourceLink,
    MCPSkillsConfig,
    MCPStdioContext,
    MCPTaskConfig,
    MCPToolResult,
    MissingDependencyError,
    MountedServerProvider,
    Namespace,
    OAuthAuthConfig,
    OAuthClientConfig,
    OAuthClientProvider,
    OAuthMetadataConfig,
    OAuthProxyConfig,
    OpenAPIImportConfig,
    OpenAPIProvider,
    OutboundURLPolicy,
    PromptController,
    PromptMessage,
    ProxyProvider,
    RateLimitingMiddleware,
    ReadinessReport,
    RedisRequestStateStore,
    RequestStateRecord,
    Resolve,
    ResponseCachingMiddleware,
    RetryMiddleware,
    Skill,
    SkillController,
    SkillFile,
    SkillIntegrityError,
    SkillSource,
    StaticTokenVerifier,
    StdioClientTransport,
    StreamableHTTPTransport,
    TelemetryMiddleware,
    TimingMiddleware,
    Tool,
    ToolTransform,
    UISurface,
    ValidationIssue,
    VersionFilter,
    Visibility,
    a2ui_tool_meta,
    a2ui_tool_result,
    agent,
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
    A2UI_A2A_EXTENSION,
    A2AA2UIConfig,
    BoundedInMemoryTaskStore,
    FileUriPolicy,
)
from litestar_mcp.a2a import A2AConfig as A2AModuleConfig
from litestar_mcp.a2a import LitestarA2A as LitestarModuleA2A
from litestar_mcp.acp import (
    ACP_PROTOCOL_VERSION,
    ACPClient,
    ACPConfig,
    ACPMCPServerPolicy,
    ACPProxyConfig,
    ACPStdioContext,
    LitestarACP,
    SubprocessTerminalHandler,
    WorkspaceFilesystemHandler,
    create_acp_proxy_controller,
    run_acp_bridge,
    run_acp_stdio,
    run_acp_ws_bridge,
)
from litestar_mcp.acp.cli import acp_group
from litestar_mcp.agent import (
    DEFAULT_ROUTE,
    FINISH_TASK_TOOL_NAME,
    Agent,
    AgentChatController,
    AgentGroup,
    AgentRuntime,
    BufferedSessionStore,
    ClassifierNode,
    ContentPart,
    DynamicWorkflow,
    Edge,
    FallbackModelProvider,
    GenerationOptions,
    GoogleGenAIClient,
    JoinNode,
    LocalEnvironment,
    MockModelClient,
    ModelCapabilities,
    ModelDelta,
    RequestInput,
    RetryConfig,
    RouteDecision,
    ServiceTier,
    ToolNode,
    TurnBudget,
    TurnRequest,
    WorkflowContext,
    WorkflowEngine,
    WorkflowEvent,
    a2a_to_tools,
    agent_to_a2a,
    agent_to_mcp,
    discover_mcp_tools,
    mcp_to_tools,
    workflow_to_mcp,
)
from litestar_mcp.agent import providers as agent_providers
from litestar_mcp.agent.bridges import acp as acp_bridges
from litestar_mcp.agent.bridges.acp import acp_to_a2a, acp_to_tools
from litestar_mcp.agent.classifiers import (
    Binary,
    Choice,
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
from litestar_mcp.agent.sessions import LitestarStoreSessionStore, MemorySessionStore, SessionSnapshot
from litestar_mcp.agent.spec import TRANSFER_TOOL_NAME
from litestar_mcp.core.context import ToolContext
from litestar_mcp.core.observability import (
    GEN_AI_AGENT_NAME,
    GEN_AI_REQUEST_MODEL,
    LITESTAR_MCP_AGENT_GROUP,
    LITESTAR_MCP_TURN_ID,
    SpanManager,
    TelemetryConfig,
)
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
from litestar_mcp.mcp.bridge import run_stdio_streamable_http_bridge
from litestar_mcp.mcp.cli import mcp_group
from litestar_mcp.mcp.client import MCPStreamableHTTPClient, mcp_request_headers, prepare_mcp_request
from litestar_mcp.mcp.executor import execute_tool
from litestar_mcp.mcp.openapi_import import import_openapi
from litestar_mcp.mcp.providers import ScopedProvider
from litestar_mcp.mcp.registry import ResourceTemplate, infer_http_method_annotations
from litestar_mcp.mcp.skills import SKILL_URI_PREFIX, SkillCatalog, load_skill_from_markdown
from litestar_mcp.mcp.transports import LitestarStoreOAuthTokenStorage, MemoryOAuthTokenStorage
from litestar_mcp.mcp.ui.aistudio import inspect_app_for_aistudio
from litestar_mcp.mcp.ui.builder import Button, CallMcpToolAction, Card, Text, register_dual_ui_surface
from litestar_mcp.queues import (
    AgentRegistry,
    DurableWorkflowEngine,
    PrincipalSnapshot,
    QueuedAgentChatController,
    QueuedTurn,
    QueuedTurnManager,
    agent_turn_channel,
)
from litestar_mcp.utils import validate_tool_descriptions
from litestar_mcp.utils.handler_signature import (
    get_advertised_handler_parameters,
    get_typed_tool_parameters,
    parameter_aliases,
    resolve_tool_argument_aliases,
)
from litestar_security import required
from litestar_security.authentication import AUTH_POLICY_OPT_KEY


class _InMemorySkillSource:
    """Async request-aware skill source used for contract verification."""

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
    """Custom injection marker exercising generic DI marker resolution."""

    __inject_marker__ = True


def test_litestar_mcp_0160_upstream_contract() -> None:
    """Verify litestar-mcp 0.25.0 public API surface, config defaults, skills, A2A, signatures, and wire aliases."""
    assert version("litestar-mcp") == "0.25.0"
    assert version("a2a-sdk") == "1.4.1"
    assert "2025-11-25" in SUPPORTED_PROTOCOL_VERSIONS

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
    assert config.route_opt is None
    assert config.skills is None
    assert config.prompt_controllers == ()
    assert config.skill_controllers == ()
    assert config.auth is None
    assert config.tool_request_state is None
    assert not hasattr(config, "register_oauth_protected_resource")
    assert not hasattr(config, "register_agent_card")
    assert A2AConfig().tenant_header == "X-A2A-Tenant"

    with pytest.raises(ValueError, match="session_ttl_seconds"):
        MCPConfig(session_ttl_seconds=True)
    with pytest.raises(ValueError, match="session_ttl_seconds"):
        MCPConfig(session_ttl_seconds=float("inf"))
    with pytest.raises(ValueError, match="subscription_keepalive_seconds"):
        MCPConfig(subscription_keepalive_seconds=float("nan"))
    with pytest.raises(ValueError, match="max_subscriptions_per_session"):
        MCPConfig(max_subscriptions_per_session=False)
    with pytest.raises(ValueError, match="stream_cleanup_timeout"):
        MCPConfig(stream_cleanup_timeout=True)
    with pytest.raises(ValueError, match="allowed_hosts"):
        MCPConfig(allowed_hosts=[" "])

    secured_config = MCPConfig(route_opt={AUTH_POLICY_OPT_KEY: required("api-key")})
    assert secured_config.route_opt is not None
    assert AUTH_POLICY_OPT_KEY in secured_config.route_opt

    assert SKILL_URI_PREFIX == "skill://"
    assert not hasattr(skills_module, "SKILL_FILE_NAME")

    fs_source = FilesystemSkillSource([Path("skills")])
    assert isinstance(fs_source, SkillSource)
    assert any(s.name == "litestar-mcp" for s in fs_source.skills)

    built_skill = Skill.build(
        "dynamic-playbook",
        "Dynamic operational playbook.",
        "# Playbook\nFollow the checklist.\n",
        files={"references/guide.md": "Step 1: Verify."},
    )
    assert built_skill.uri == "skill://dynamic-playbook/SKILL.md"
    assert any(f.relative_path == "references/guide.md" for f in built_skill.files)
    inline_file = SkillFile.from_content("dynamic-playbook", "notes.txt", "hello")
    assert inline_file.uri == "skill://dynamic-playbook/notes.txt"
    assert inline_file.size == 5

    from_content_skill = Skill.from_content(
        "---\nname: inline-playbook\ndescription: Inline skill.\n---\n# Inline\nBody.\n",
        files={"references/guide.md": "Guide text"},
    )
    assert from_content_skill.uri == "skill://inline-playbook/SKILL.md"
    with pytest.raises(ValueError, match="YAML aliases"):
        Skill.from_content("---\nname: &alias_name inline\ndescription: *alias_name\n---\n# Body\n")

    mem_source = _InMemorySkillSource([built_skill])
    assert isinstance(mem_source, SkillSource)

    skills_config = MCPSkillsConfig(paths=[Path("skills")], sources=[mem_source])
    assert skills_config.directory_read is True
    assert skills_config.max_files_per_skill == 512
    assert skills_config.max_bytes_per_skill == 16_777_216
    assert len(skills_config.sources) == 1

    catalog = SkillCatalog.from_config(skills_config)
    dummy_request = RequestFactory().get("/")

    async def _verify_catalog() -> None:
        mcp_skill = await catalog.get(dummy_request, "skill://litestar-mcp/SKILL.md")
        assert mcp_skill is not None
        dyn_skill = await catalog.get(dummy_request, "skill://dynamic-playbook/SKILL.md")
        assert dyn_skill is not None
        listing = await catalog.list_directory(dummy_request, "skill://litestar-mcp")
        assert listing is not None
        file_match = await catalog.get_file(dummy_request, "skill://dynamic-playbook/references/guide.md")
        assert file_match is not None
        raw = await catalog.read_file(dummy_request, file_match)
        assert raw == b"Step 1: Verify."

    asyncio.run(_verify_catalog())

    a2a_config = A2AConfig()
    assert a2a_config.path == "/a2a"
    assert a2a_config.agent_card_path == "/.well-known/agent-card.json"
    assert cast("Any", a2a_config).guards == ()
    assert a2a_config.route_opt == {}
    assert a2a_config.context_builder is None
    assert a2a_config.include_in_schema is False
    assert a2a_config.agent_card_max_age == 300
    assert a2a_config.stream_cleanup_timeout == 5.0
    assert A2AConfig is A2AModuleConfig
    assert LitestarA2A is LitestarModuleA2A

    assert MCPOptKeys().tool == "mcp_tool"
    assert MCPOptKeys().resource == "mcp_resource"
    assert MCPOptKeys().prompt == "mcp_prompt"
    assert MCPOptKeys().for_field("description", "tool") == "mcp_description"
    assert MCPOptKeys().for_field("description", "resource") == "mcp_resource_description"
    assert MCPOptKeys().for_field("description", "prompt") == "mcp_prompt_description"

    exported_symbols = (
        LitestarMCP,
        LitestarA2A,
        MCP,
        A2AConfig,
        AfterToolCallHook,
        BeforeToolCallHook,
        FilesystemSkillSource,
        MCPConfig,
        MCPController,
        MCPOptKeys,
        MCPSkillsConfig,
        MCPTaskConfig,
        MCPBlobResource,
        MCPResourceLink,
        MCPToolResult,
        MCPInputRequiredResult,
        MCPRequestContext,
        MCPRequestStateConfig,
        MCPRequestStateStore,
        MCPStdioContext,
        PromptController,
        PromptMessage,
        RedisRequestStateStore,
        RequestStateRecord,
        ResourceTemplate,
        Skill,
        SkillCatalog,
        SkillController,
        SkillFile,
        SkillIntegrityError,
        SkillSource,
        Tool,
        agent,
        confirm_tool_call,
        get_mcp_request_context,
        mcp_tool,
        mcp_resource,
        mcp_prompt,
        prompt,
        tool,
        LitestarMCPError,
        MissingDependencyError,
        BridgeConnectionError,
        BridgeMessageTooLargeError,
        run_stdio_streamable_http_bridge,
    )
    assert all(symbol is not None for symbol in exported_symbols)

    progress_sig = inspect.signature(MCPRequestContext.report_progress)
    assert {"self", "progress", "total", "message"}.issubset(progress_sig.parameters.keys())

    tool_sig = inspect.signature(mcp_tool)
    expected_tool_params = {
        "name",
        "description",
        "agent_instructions",
        "when_to_use",
        "returns",
        "input_schema",
        "output_schema",
        "annotations",
        "scopes",
        "task_support",
        "task_input_before_start",
    }
    assert expected_tool_params.issubset(tool_sig.parameters.keys())

    resource_sig = inspect.signature(mcp_resource)
    expected_resource_params = {
        "name",
        "uri_template",
        "mime_type",
        "description",
        "agent_instructions",
        "when_to_use",
        "returns",
    }
    assert expected_resource_params.issubset(resource_sig.parameters.keys())

    prompt_sig = inspect.signature(mcp_prompt)
    expected_prompt_params = {"name", "title", "description", "arguments", "icons"}
    assert expected_prompt_params.issubset(prompt_sig.parameters.keys())

    mcp_init_sig = inspect.signature(MCP.__init__)
    expected_mcp_params = {"self", "name", "instructions", "config", "plugins", "route_handlers"}
    assert expected_mcp_params.issubset(mcp_init_sig.parameters.keys())

    mcp_run_sig = inspect.signature(MCP.run)
    assert mcp_run_sig.parameters["transport"].default == "streamable-http"

    commands = cast("dict[str, Any]", getattr(mcp_group, "commands", {}))
    assert "list-tools" in commands
    assert "list-resources" in commands
    assert "run" in commands
    assert "bridge" in commands
    assert "stdio" in commands

    @get("/items", mcp_tool="filter_items", sync_to_thread=False)
    def filter_items(
        category_name_in: Annotated[list[str] | None, QueryParameter(name="categoryNameIn")] = None,
        page_size: Annotated[int, QueryParameter(name="pageSize")] = 20,
        trace_id: Annotated[str | None, HeaderParameter(name="X-Trace-Id")] = None,
        session_cookie: Annotated[str | None, CookieParameter(name="sid")] = None,
    ) -> dict[str, Any]:
        return {
            "category_name_in": category_name_in,
            "page_size": page_size,
            "trace_id": trace_id,
            "session_cookie": session_cookie,
        }

    class NotesController(Controller):
        path = "/notes"

        @get("/{note_id:int}", mcp_tool="get_note", sync_to_thread=False)
        def get_note(self, note_id: Annotated[int, PathParameter()]) -> dict[str, int]:
            return {"id": note_id}

    @post("/optional-body", mcp_tool="optional_body", sync_to_thread=False)
    def optional_body(data: Any = "declared-default") -> dict[str, Any]:
        return {"received": data}

    plugin = LitestarMCP()
    app = Litestar(route_handlers=[filter_items, NotesController, optional_body], plugins=[plugin])
    plugin.on_startup(app)

    filter_handler = plugin.discovered_tools["filter_items"]
    schema = generate_schema_for_handler(filter_handler)
    assert "categoryNameIn" in schema["properties"]
    assert "pageSize" in schema["properties"]
    assert "category_name_in" not in schema["properties"]
    assert parameter_aliases(filter_handler) == {
        "categoryNameIn": "category_name_in",
        "pageSize": "page_size",
    }

    advertised = get_advertised_handler_parameters(filter_handler)
    resolved, consumed, legacy = resolve_tool_argument_aliases(
        {"category_name_in": ["legacy"], "categoryNameIn": ["wire"]},
        advertised,
    )
    assert resolved["categoryNameIn"] == ["wire"]
    assert {"category_name_in", "categoryNameIn"}.issubset(consumed)
    assert legacy == {"category_name_in": "categoryNameIn"}

    note_handler = plugin.discovered_tools["get_note"]
    assert asyncio.run(execute_tool(note_handler, app, {"note_id": 7}, request=None)) == {"id": 7}

    body_handler = plugin.discovered_tools["optional_body"]
    assert asyncio.run(execute_tool(body_handler, app, {}, request=None)) == {"received": "declared-default"}
    assert asyncio.run(execute_tool(body_handler, app, {"data": False}, request=None)) == {"received": False}
    assert asyncio.run(execute_tool(body_handler, app, {"data": {}}, request=None)) == {"received": {}}


def test_litestar_mcp_0160_controllers_universal_di_and_reserved_kwargs() -> None:
    """Verify SkillController, PromptController, universal DI, router discovery, and RESERVED_KWARGS aliasing."""

    async def provide_prefix() -> str:
        return "ord"

    class OrdersSkillController(SkillController):
        name = "orders"
        description = "Order lookup and summarization skill."
        instructions = "Always validate order IDs before mutating state."
        tags = ("commerce", "orders")
        examples = ("Search orders matching 'widget'",)
        dependencies = {"prefix": Provide(provide_prefix)}

        async def _search_orders(self, query: str, prefix: str) -> dict[str, str]:
            return {"matched": f"{prefix}:{query}"}

        search_orders = tool(name="search_orders", description="Search orders by query string.")(_search_orders)

        @prompt(description="Draft a customer order summary.")
        async def summarize_order(self, order_id: str) -> list[PromptMessage]:
            return [
                PromptMessage.user(f"Summarize order {order_id}"),
                PromptMessage.assistant(f"Order {order_id} summary ready."),
            ]

    controller_instance = OrdersSkillController()
    assert controller_instance.qualify_prompt_name("summarize_order") == "orders/summarize_order"
    assert controller_instance.get_instructions() == "Always validate order IDs before mutating state."
    controller_tools = controller_instance.get_tools()
    assert len(controller_tools) == 1
    assert controller_tools[0].name == "search_orders"
    assert "query" in controller_tools[0].input_schema["properties"]
    assert "prefix" not in controller_tools[0].input_schema["properties"]

    agent_skill = controller_instance.to_agent_skill()
    assert agent_skill["id"] == "orders"
    assert agent_skill["tags"] == ["commerce", "orders"]

    nested_router = Router(path="/v1", route_handlers=[OrdersSkillController])
    plugin = LitestarMCP()
    app = Litestar(route_handlers=[nested_router], plugins=[plugin])
    plugin.on_startup(app)

    assert "search_orders" in plugin.discovered_tools
    assert "orders/summarize_order" in plugin.discovered_prompts
    search_handler = plugin.discovered_tools["search_orders"]
    typed_params = get_typed_tool_parameters(search_handler)
    assert typed_params is not None
    assert [param.wire_name for param in typed_params] == ["query"]
    assert "prefix" in inspect.signature(search_handler.fn).parameters
    assert "query" not in inspect.signature(search_handler.fn).parameters
    assert asyncio.run(execute_tool(search_handler, app, {"query": "widget"}, request=None)) == {
        "matched": "ord:widget"
    }

    class _TenantService:
        def __init__(self, tenant: str) -> None:
            self.tenant = tenant

    async def _inspect_tenant(
        resource_id: str,
        svc: Annotated[_TenantService, _CustomInjectMarker()],
    ) -> dict[str, str]:
        return {"tenant": svc.tenant, "resource_id": resource_id}

    inspect_tenant: Tool = tool(name="inspect_tenant", description="Inspect tenant context.")(_inspect_tenant)

    assert "resource_id" in inspect_tenant.input_schema["properties"]
    assert "svc" not in inspect_tenant.input_schema["properties"]

    ctx = ToolContext(
        dependency_resolver=lambda _name, annotation, _ctx: (
            _TenantService("acme") if annotation is _TenantService else None
        )
    )
    assert asyncio.run(inspect_tenant.execute({"resource_id": "r-1"}, context=ctx)) == {
        "tenant": "acme",
        "resource_id": "r-1",
    }
    resolved_result = asyncio.run(
        inspect_tenant.execute(
            {"resource_id": "r-2"},
            resolved_dependencies={"svc": _TenantService("beta")},
        )
    )
    assert resolved_result == {"tenant": "beta", "resource_id": "r-2"}
    with pytest.raises(ToolArgumentError, match="unexpected injected parameter"):
        asyncio.run(inspect_tenant.execute({"resource_id": "r-1", "svc": "injected"}))


def test_litestar_mcp_0160_agent_runtime_workflow_and_bridges() -> None:
    """Verify Agent, AgentGroup, AgentRuntime, GoogleGenAIClient defaults, DynamicWorkflow, and MCP/A2A bridges."""
    genai_sig = inspect.signature(GoogleGenAIClient.__init__)
    assert genai_sig.parameters["model"].default == "gemini-4-hydrogen"
    assert "http_client" in genai_sig.parameters

    async def _fetch_order_status(order_id: str) -> dict[str, str]:
        return {"order_id": order_id, "status": "shipped"}

    fetch_order_status: Tool = tool(name="fetch_order_status", description="Fetch order status.")(_fetch_order_status)

    class BillingSkill(SkillController):
        name = "billing"
        description = "Billing operations."
        tags = ("finance",)

        async def _refund_invoice(self, invoice_id: str) -> dict[str, str]:
            return {"invoice_id": invoice_id, "refunded": "true"}

        refund_invoice = tool(name="refund_invoice", description="Refund invoice.")(_refund_invoice)

    specialist = Agent(
        name="billing_specialist",
        description="Handles billing inquiries.",
        instructions="Resolve billing questions.",
        tools=(fetch_order_status,),
        skills=(BillingSkill,),
    )
    coordinator = Agent(
        name="triage_coordinator",
        description="Routes requests to specialists.",
        instructions="Delegate billing questions to billing_specialist.",
    )
    group = AgentGroup(coordinator=coordinator, specialists=(specialist,))
    assert TRANSFER_TOOL_NAME == "transfer_to_agent"
    assert group.get_agent("billing_specialist") is specialist

    mock_model = MockModelClient(
        responses=[
            [
                ModelDelta(
                    event_type="tool_call",
                    call_id="call-1",
                    tool_name="transfer_to_agent",
                    arguments={"target_agent": "billing_specialist"},
                )
            ],
            [ModelDelta(event_type="delta", text="Invoice refunded by specialist.")],
        ]
    )
    store = MemorySessionStore()
    runtime = AgentRuntime(
        group,
        default_model=mock_model,
        budget=TurnBudget(max_turns=5, max_tool_calls=10, timeout_seconds=30.0),
        sessions=store,
    )

    turn_resp = asyncio.run(runtime.run_turn(TurnRequest(user_message="Refund my invoice", session_id="sess-1")))
    assert turn_resp.output == "Invoice refunded by specialist."
    assert turn_resp.content == "Invoice refunded by specialist."
    assert turn_resp.agent_name == "billing_specialist"

    history = asyncio.run(runtime.get_history(ToolContext(), turn_resp.session_id))
    assert history is not None
    assert len(history) >= 2

    workflow = DynamicWorkflow(name="order-pipeline")

    async def step_ingest(ctx: WorkflowContext) -> str:
        return f"ingested:{ctx.state['item']}"

    async def step_verify(ctx: WorkflowContext) -> str:
        prior = ctx.step_results["ingest"].output
        return f"verified:{prior}"

    workflow.add_node("ingest", handler=step_ingest)
    workflow.add_node("verify", handler=step_verify, depends_on=("ingest",))
    engine = WorkflowEngine(default_runtime=runtime)
    wf_ctx = asyncio.run(engine.execute_run(workflow, {"item": "sku-9"}))
    assert wf_ctx.step_results["verify"].output == "verified:ingested:sku-9"
    assert wf_ctx.node_outputs["verify"] == "verified:ingested:sku-9"

    mcp_bridge_plugin = agent_to_mcp(specialist, path="/mcp")
    assert isinstance(mcp_bridge_plugin, LitestarMCP)
    bridge_app = Litestar(route_handlers=[], plugins=[mcp_bridge_plugin])
    mcp_bridge_plugin.on_startup(bridge_app)
    bridged_tools = mcp_to_tools(mcp_bridge_plugin)
    bridged_names = {t.name for t in bridged_tools}
    assert {"fetch_order_status", "refund_invoice"}.issubset(bridged_names)

    a2a_bridge_plugin = agent_to_a2a(
        specialist,
        path="/a2a",
        base_url="https://api.example.com",
        runtime=runtime,
        tenant_header="X-Custom-Tenant",
        enable_http_json=True,
    )
    assert isinstance(a2a_bridge_plugin, LitestarA2A)
    assert a2a_bridge_plugin.config.tenant_header == "X-Custom-Tenant"
    assert a2a_bridge_plugin.config.enable_http_json is True
    assert {iface.protocol_binding for iface in a2a_bridge_plugin.agent_card.supported_interfaces} == {
        "JSONRPC",
        "HTTP+JSON",
    }
    skill_ids = {s.id for s in a2a_bridge_plugin.agent_card.skills}
    assert "billing" in skill_ids

    for provider_name in (
        "AnthropicProvider",
        "OpenAIProvider",
        "AzureOpenAIProvider",
        "OpenRouterProvider",
        "BedrockProvider",
        "OllamaProvider",
        "OpenAICompatibleProvider",
        "ProviderTransport",
        "ProviderDialect",
        "ProviderHTTPError",
        "ProviderStreamError",
        "WireHistoryMemo",
    ):
        assert provider_name in agent_providers.__all__
        assert getattr(agent_providers, provider_name) is not None

    raw_msg = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "fetch_order_status", "arguments": {"order_id": "100"}},
    }
    prepared = prepare_mcp_request(raw_msg)
    headers = mcp_request_headers(prepared)
    assert prepared["method"] == "tools/call"
    assert "io.modelcontextprotocol/protocolVersion" in prepared["params"]["_meta"]
    assert headers["Mcp-Method"] == "tools/call"
    assert headers["Mcp-Name"] == "fetch_order_status"
    assert mcp_request_headers({"method": "server/discover"})["Mcp-Method"] == "server/discover"
    assert MCPStreamableHTTPClient is not None
    assert discover_mcp_tools is not None
    assert AgentChatController is not None
    assert LitestarStoreSessionStore is not None


def test_litestar_mcp_0160_queues_and_observability() -> None:
    """Verify distributed queue primitives and OpenTelemetry SpanManager contracts."""
    assert QueuedAgentChatController is not None
    assert QueuedAgentChatController.allow_client_dynamic_context is False
    assert QueuedTurnManager is not None
    assert QueuedTurn is not None
    assert PrincipalSnapshot is not None
    assert agent_turn_channel("turn-42") == "litestar_mcp:agent:turn-42"
    assert agent_turn_channel("turn-42", owner="alice") == "litestar_mcp:agent:alice:turn-42"

    durable_engine = DurableWorkflowEngine([], store_ttl_seconds=7200)
    assert durable_engine.store_ttl_seconds == 7200

    registry = AgentRegistry()
    sample_agent = Agent(name="worker_agent", instructions="Handle queued turns.")
    worker_runtime = AgentRuntime(sample_agent, default_model=MockModelClient())
    registry.register("worker_agent", worker_runtime)
    assert registry.get("worker_agent") is worker_runtime
    assert registry.get("unknown_agent") is None

    telemetry = TelemetryConfig(enable_spans=False)
    span_manager = SpanManager(telemetry)
    assert span_manager.is_enabled is False
    assert GEN_AI_AGENT_NAME == "gen_ai.agent.name"
    assert GEN_AI_REQUEST_MODEL == "gen_ai.request.model"
    assert LITESTAR_MCP_AGENT_GROUP == "litestar_mcp.agent.group"
    assert LITESTAR_MCP_TURN_ID == "litestar_mcp.turn.id"

    violations = validate_tool_descriptions(
        [
            {
                "name": "nested_tool",
                "description": "Valid tool summary.",
                "inputSchema": {
                    "type": "object",
                    "description": "Root summary exempt from check " * 40,
                    "properties": {
                        "nested": {
                            "anyOf": [
                                {"type": "string", "description": "x" * 20},
                                {"type": "null"},
                            ]
                        }
                    },
                },
            }
        ],
        max_param_description_length=10,
    )
    assert len(violations) == 1
    assert "nested" in violations[0]


@pytest.mark.anyio
async def test_litestar_mcp_0210_host_and_structured_content() -> None:
    """Verify allowed_hosts HTTP 403 enforcement and automatic structuredContent emission for dict tool results."""

    @post("/ping", mcp_tool="ping_tool", sync_to_thread=False)
    def ping_tool(message: Annotated[str, QueryParameter()]) -> dict[str, str]:
        return {"echo": message}

    app = Litestar(
        route_handlers=[ping_tool],
        plugins=[LitestarMCP(MCPConfig(allowed_hosts=["allowed.example.com"]))],
    )
    payload = prepare_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "ping_tool", "arguments": {"message": "hi"}},
        }
    )
    headers = mcp_request_headers(payload)

    async with AsyncTestClient(app=app, raise_server_exceptions=True) as client:
        rejected = await client.post("/mcp", json=payload, headers={**headers, "Host": "blocked.example.com"})
        assert rejected.status_code == 403

        accepted = await client.post("/mcp", json=payload, headers={**headers, "Host": "allowed.example.com"})
        assert accepted.status_code == 200
        body = accepted.json()
        assert body["result"]["isError"] is False
        assert body["result"]["structuredContent"] == {"echo": "hi"}


class _FakeRedisClient:
    """Minimal async Redis 6.2+ client implementing set and getdel for contract tests."""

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
    """Populate a fixed principal on HTTP requests for contract tests."""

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


def test_litestar_mcp_022x_request_state_and_task_config() -> None:
    """Verify MCPRequestStateConfig, RedisRequestStateStore round-trips, and MCPTaskConfig executor checks."""
    defaults = MCPRequestStateConfig()
    assert defaults.ttl_seconds == 300
    assert defaults.max_pending == 1024
    assert defaults.store is None
    assert defaults.secret is None
    assert defaults.namespace == ""
    assert defaults.owner_key is None

    fake_redis = _FakeRedisClient()
    state_store = RedisRequestStateStore(fake_redis)
    with pytest.raises(ValueError, match="ttl_seconds"):
        MCPRequestStateConfig(ttl_seconds=0)
    with pytest.raises(ValueError, match="ttl_seconds"):
        MCPRequestStateConfig(ttl_seconds=True)
    with pytest.raises(ValueError, match="max_pending"):
        MCPRequestStateConfig(max_pending=False)
    with pytest.raises(ValueError, match="32 bytes"):
        MCPRequestStateConfig(secret=b"short")
    with pytest.raises(ValueError, match="shared request-state store"):
        MCPRequestStateConfig(store=state_store, namespace="app")
    with pytest.raises(ValueError, match="shared request-state store"):
        MCPRequestStateConfig(store=state_store, secret=b"k" * 32, namespace=" ")

    record = RequestStateRecord(
        expires_at=time.time() + 60.0,
        state="saved-state",
        requests={"confirmation": {"method": "elicitation/create"}},
        confirmation_id="publish-report",
    )

    async def _verify_store() -> None:
        await state_store.issue("state:1", record, 60)
        with pytest.raises(RuntimeError, match="Cannot allocate"):
            await state_store.issue("state:1", record, 60)
        consumed = await state_store.consume("state:1")
        assert consumed == record
        assert await state_store.consume("state:1") is None

    asyncio.run(_verify_store())

    with pytest.raises(ValueError, match="executor"):
        MCPTaskConfig(executor=cast("Any", True))
    with pytest.raises(ValueError, match="executor"):
        MCPTaskConfig(executor=cast("Any", "unknown"))
    assert MCPTaskConfig(executor="in_process").executor is None
    assert MCPTaskConfig(executor=False).executor is None


@pytest.mark.parametrize(
    ("http_methods", "expected"),
    [
        (["QUERY"], {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}),
        (["GET", "HEAD", "QUERY"], {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}),
        (["GET", "POST"], {}),
        (["PUT"], {"readOnlyHint": False, "idempotentHint": True}),
        (["DELETE"], {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True}),
        (["POST"], {"readOnlyHint": False}),
    ],
)
def test_litestar_mcp_022x_infer_http_method_annotations(
    http_methods: list[str],
    expected: dict[str, bool],
) -> None:
    """Verify RFC 10008 QUERY annotation inference and existing HTTP verb mappings."""
    fake_handler = SimpleNamespace(http_methods=set(http_methods))
    assert infer_http_method_annotations(cast("Any", fake_handler)) == expected


@pytest.mark.parametrize(
    "raw_message",
    [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": None},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": "invalid"},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": None}},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": []}},
    ],
)
def test_litestar_mcp_022x_prepare_mcp_request_preserves_malformed(raw_message: dict[str, Any]) -> None:
    """Verify prepare_mcp_request leaves non-mapping params and _meta untouched."""
    assert prepare_mcp_request(raw_message) == raw_message


def test_litestar_mcp_022x_auth_override_csrf_user_id_and_transport() -> None:
    """Verify MCPConfig.auth precedence, CSRF policy inheritance, user_id resolution, and ProviderTransport timeout."""
    primary_auth = required("primary")
    fallback_auth = required("fallback")
    mcp_plugin = LitestarMCP(MCPConfig(auth=primary_auth, route_opt={"auth": fallback_auth}))
    a2a_agent = Agent(name="policy_agent", instructions="Check route policies.")
    a2a_plugin = agent_to_a2a(a2a_agent, path="/a2a", base_url="https://api.example.com")
    app = Litestar(route_handlers=[], plugins=[mcp_plugin, a2a_plugin])

    mcp_handlers = [
        handler
        for app_route in app.routes
        if isinstance(app_route, HTTPRoute) and app_route.path == "/mcp"
        for handler in app_route.route_handlers
        if getattr(handler, "name", None) in {"mcp_jsonrpc", "mcp_get", "mcp_delete"}
    ]
    assert len(mcp_handlers) == 3
    assert all(handler.opt["auth"] == primary_auth for handler in mcp_handlers)
    assert all("exclude_from_csrf" not in handler.opt for handler in mcp_handlers)

    a2a_handlers = [
        handler
        for app_route in app.routes
        if isinstance(app_route, HTTPRoute) and app_route.path == "/a2a"
        for handler in app_route.route_handlers
        if "POST" in handler.http_methods
    ]
    card_handlers = [
        handler
        for app_route in app.routes
        if isinstance(app_route, HTTPRoute) and app_route.path == "/.well-known/agent-card.json"
        for handler in app_route.route_handlers
        if "GET" in handler.http_methods
    ]
    assert a2a_handlers and all("exclude_from_csrf" not in handler.opt for handler in a2a_handlers)
    assert card_handlers and all("exclude_from_csrf" not in handler.opt for handler in card_handlers)
    assert card_handlers and all(handler.opt.get("exclude_from_auth") is True for handler in card_handlers)

    assert ToolContext(user={"user_id": "u-9"}).owner_key() == "default:u-9"
    assert ToolContext(user={"user_id": True}).owner_key() is None

    transport_sig = inspect.signature(agent_providers.ProviderTransport.__init__)
    assert "timeout" in transport_sig.parameters
    transport: Any = agent_providers.ProviderTransport()
    assert isinstance(transport._timeout, httpx2.Timeout)
    assert transport._timeout.read == 300.0


@pytest.mark.anyio
async def test_litestar_mcp_022x_confirm_tool_call_meta_and_standalone_json_body() -> None:
    """Verify confirm_tool_call single-use handles, frozen MCPRequestContext.meta, and standalone JSON-body dispatch."""

    @post("/reports/publish", mcp_tool="publish_report")
    async def publish_report(
        report_id: Annotated[str, QueryParameter()],
    ) -> MCPInputRequiredResult | dict[str, Any]:
        ctx = get_mcp_request_context()
        assert isinstance(ctx.meta, MappingProxyType)
        assert isinstance(ctx.meta["trace"]["tags"], tuple)
        if challenge := confirm_tool_call("Publish this report?", confirmation_id=f"publish:{report_id}"):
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
        "_meta": {"trace": {"tags": ["alpha", "beta"]}},
    }
    first_payload = prepare_mcp_request(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": base_params},
        capabilities={"elicitation": {"form": {}}},
    )
    async with AsyncTestClient(app=app, raise_server_exceptions=True) as client:
        first = await client.post("/mcp", json=first_payload, headers=mcp_request_headers(first_payload))
        assert first.status_code == 200
        first_result = first.json()["result"]
        assert first_result["resultType"] == "input_required"
        handle = first_result["requestState"]
        assert "confirmation" in first_result["inputRequests"]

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
        assert second.status_code == 200
        assert second.json()["result"]["structuredContent"] == {"published": "r-1"}

        replay = await client.post("/mcp", json=retry_payload, headers=mcp_request_headers(retry_payload))
        assert replay.json()["error"]["code"] == -32602

    standalone: Any = MCP("typed-standalone")

    async def search_nested(filters: _NestedFilter, labels: list[str] | None = None) -> dict[str, Any]:
        return {"tag": filters.tag, "limit": filters.limit, "labels": labels}

    standalone.tool(name="search_nested")(search_nested)

    standalone_payload = prepare_mcp_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search_nested", "arguments": {"filters": {"tag": "ops", "limit": 5}, "labels": []}},
        }
    )
    async with AsyncTestClient(app=standalone.app, raise_server_exceptions=True) as client:
        response = await client.post(
            "/mcp",
            json=standalone_payload,
            headers=mcp_request_headers(standalone_payload),
        )
        assert response.status_code == 200
        assert response.json()["result"]["structuredContent"] == {"tag": "ops", "limit": 5, "labels": []}


def test_litestar_mcp_023_to_025_contracts() -> None:
    """Verify 0.23.0-0.25.0 OAuth, middleware, ACP, A2UI, composition, clients, classifiers, hooks, and workflows."""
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
    acp_commands = set(cast("dict[str, Any]", getattr(acp_group, "commands", {})).keys())
    assert {"bridge", "stdio"} <= acp_commands

    cfg = MCPConfig()
    for field_name in ("a2ui", "oauth", "completions", "middleware", "telemetry", "providers", "transforms"):
        assert hasattr(cfg, field_name)
    assert MCPTaskConfig().max_tasks_per_owner == 1024
    assert MCPSkillsConfig(paths=[Path("skills")]).exclude_skills == frozenset()
    assert MCPOptKeys().version == "mcp_version"
    assert MCPOptKeys().tool_version == "mcp_tool_version"
    assert MCPOptKeys().resource_version == "mcp_resource_version"
    assert MCPOptKeys().prompt_version == "mcp_prompt_version"
    assert "version" in inspect.signature(mcp_tool).parameters
    assert "version" in inspect.signature(mcp_resource).parameters
    assert "version" in inspect.signature(mcp_prompt).parameters
    assert callable(LitestarMCP.mount)
    assert callable(LitestarMCP.add_provider)
    assert callable(LitestarMCP.add_transform)
    assert callable(MCP.from_openapi)
    assert callable(MCP.mount)
    assert callable(MCP.completion)

    assert ACP_PROTOCOL_VERSION == 1
    assert isinstance(ACPConfig(), ACPConfig)
    assert isinstance(ACPMCPServerPolicy(), ACPMCPServerPolicy)
    acp_symbols: tuple[object, ...] = (
        LitestarACP,
        ACPClient,
        ACPProxyConfig,
        ACPStdioContext,
        WorkspaceFilesystemHandler,
        SubprocessTerminalHandler,
        create_acp_proxy_controller,
        run_acp_stdio,
        run_acp_bridge,
        run_acp_ws_bridge,
        acp_bridges.__dict__["agent_to_acp"],
        acp_to_tools,
        acp_to_a2a,
    )
    assert all(sym is not None for sym in acp_symbols)

    for oauth_sym in (
        OAuthAuthConfig,
        OAuthMetadataConfig,
        JWTVerifier,
        IntrospectionTokenVerifier,
        StaticTokenVerifier,
        OAuthProxyConfig,
        OAuthProxyService,
        MCPOAuthMiddleware,
        github_oauth_provider,
        google_oauth_provider,
        oidc_provider,
    ):
        assert oauth_sym is not None

    for mw_cls in (
        MCPMiddleware,
        ErrorHandlingMiddleware,
        LoggingMiddleware,
        RateLimitingMiddleware,
        ResponseCachingMiddleware,
        RetryMiddleware,
        TelemetryMiddleware,
        TimingMiddleware,
    ):
        assert issubclass(mw_cls, MCPMiddleware)
    assert callable(SpanManager.configure_tracer)
    assert callable(validate_mcp_readiness)
    assert ReadinessReport is not None
    assert ValidationIssue is not None

    assert A2UI_EXTENSION == "org.a2ui/ui"
    assert A2UI_MIME_TYPE == "application/a2ui+json"
    assert A2UI_A2A_EXTENSION is not None
    assert isinstance(A2UIConfig(), A2UIConfig)
    assert isinstance(A2AA2UIConfig(), A2AA2UIConfig)
    surface = UISurface(
        "health",
        root=Card(
            id="card-1",
            title="Health",
            children=(
                Text(id="t1", text="OK"),
                Button(id="b1", label="Refresh", action=CallMcpToolAction(name="ping")),
            ),
        ),
    )
    assert surface.to_a2ui_messages()
    assert callable(a2ui_tool_meta)
    assert callable(a2ui_tool_result)
    assert callable(register_dual_ui_surface)
    assert callable(export_aistudio_project)
    assert callable(inspect_app_for_aistudio)

    for comp_sym in (
        LocalProvider,
        MountedServerProvider,
        ProxyProvider,
        ScopedProvider,
        Namespace,
        ToolTransform,
        Visibility,
        VersionFilter,
        CodeMode,
        CodeModeConfig,
        OutboundURLPolicy,
        HeaderForwardingPolicy,
        create_proxy,
        OpenAPIProvider,
        OpenAPIImportConfig,
        import_openapi,
        StreamableHTTPTransport,
        StdioClientTransport,
        LegacySSEClientTransport,
        ClientGroup,
        OAuthClientConfig,
        OAuthClientProvider,
        MemoryOAuthTokenStorage,
        LitestarStoreOAuthTokenStorage,
        load_mcp_servers_config,
        load_client_group,
        mcp_completion,
        CompletionRegistry,
        CompletionResult,
        Elicit,
        Resolve,
        ElicitationDeclinedError,
        ElicitationResponse,
        load_skill_from_markdown,
        SubscriptionManager,
        MCP_SUBSCRIPTION_BROKER_CHANNEL,
        ASYNCAPI_OPT_KEY,
    ):
        assert comp_sym is not None
    assert isinstance(ASYNCAPI_INSTALLED, bool)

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
    for agent_sym in (
        Choice,
        Binary,
        Score,
        RefusalAnswer,
        LlmClassifier,
        ServiceTier,
        ModelCapabilities,
        GenerationOptions,
        FallbackModelProvider,
        FINISH_TASK_TOOL_NAME,
        ContentPart,
        ClassifierToolGate,
        CompactionHook,
        ContextFilterHook,
        ModelConsultTool,
        OutputScreeningHook,
        ReflectAndRetryHook,
        ToolCallIntegrityHook,
        BufferedSessionStore,
        SessionSnapshot,
        LocalEnvironment,
        Edge,
        DEFAULT_ROUTE,
        RouteDecision,
        ClassifierNode,
        JoinNode,
        ToolNode,
        RetryConfig,
        RequestInput,
        WorkflowEvent,
        a2a_to_tools,
        workflow_to_mcp,
        BoundedInMemoryTaskStore,
        FileUriPolicy,
    ):
        assert agent_sym is not None

    assert {"mode", "input_schema", "output_schema", "generation_options"} <= set(
        inspect.signature(Agent.__init__).parameters
    )
    assert callable(Agent.as_tool)
    assert "delegation_mode" in inspect.signature(AgentGroup.__init__).parameters
    assert "mode" in inspect.signature(agent_to_mcp).parameters
    assert callable(DynamicWorkflow.add_edge)
    assert callable(DynamicWorkflow.add_routes)
    assert callable(WorkflowEngine.resume_run)
    assert callable(WorkflowEngine.stream_run)
    assert callable(DurableWorkflowEngine.resume)
    assert callable(DurableWorkflowEngine.cancel)
    assert {"a2ui", "file_uri_policy", "max_tasks", "task_ttl_seconds"} <= set(A2AConfig.__dataclass_fields__)
