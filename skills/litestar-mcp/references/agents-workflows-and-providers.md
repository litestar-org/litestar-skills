# Agents, Providers, Classifiers, Hooks, and Graph Workflows

## Agents, Modes, and `AgentGroup` (`litestar_mcp.agent`)

`Agent` supports three execution modes (`mode="chat" | "task" | "single_turn"`), typed `input_schema` and `output_schema` validation, `generation_options: GenerationOptions | None`, and `agent.as_tool()` to expose a sub-agent as a callable `Tool` (task mode finishes via `FINISH_TASK_TOOL_NAME`). `AgentGroup` adds `delegation_mode` to control handoff vs tool-style specialist delegation. Multimodal inputs use `ContentPart`.

## Streaming `httpx2` Model Providers (`litestar_mcp.agent.providers`)

All streaming providers share `ProviderTransport` (with streaming-safe `httpx2.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)`), support `aclose()`, `ServiceTier`, `ModelCapabilities`, `GenerationOptions`, and `FallbackModelProvider(models=[...], on_failover=...)` for automatic failover. Use `MockModelClient` in unit tests.

| Provider / Client | Default Model (`0.25.0`) | Notes |
| --- | --- | --- |
| `GoogleProvider` / `GoogleGenAIClient` | `"gemini-4-hydrogen"` | `GoogleProvider` uses `httpx2`; `GoogleGenAIClient` uses `google-genai` extra |
| `AnthropicProvider` | `"claude-sonnet-5-5"` | Supports `AnthropicThinking` and `AnthropicOutputConfig` |
| `BedrockProvider` | `"global.anthropic.claude-sonnet-5-5"` | Restricts ambient AWS credentials to official `bedrock-runtime` / `bedrock-runtime-fips` HTTPS endpoints |
| `OpenAIProvider` / `AzureOpenAIProvider` | `"gpt-6.2-sol"` (OpenAI) / deployment-scoped (Azure) | Supports `OpenAIReasoning` |
| `OpenRouterProvider` | `"google/gemini-4-hydrogen"` | Multi-vendor gateway |
| `OllamaProvider` | `"gemma4"` | Local Ollama server |
| `OpenAICompatibleProvider` | Caller-specified (`xai`: `"grok-4.7"`, `deepseek`: `"deepseek-flash"`, `groq`: `"openai/gpt-oss-120b"`) | Any OpenAI-compatible endpoint |

`AnthropicProvider`, `OpenAIProvider`, and `BedrockProvider` reject duplicate or empty `call_id`s and ignore explicit `null` usage delta fields.

## Structured Classifiers (`litestar_mcp.agent.classifiers`)

Use typed question specs (`Choice`, `Binary`, `Score`, plus `RefusalAnswer`) with dedicated decision-model backends or any `ModelClient` via `LlmClassifier`:

- `GeminiDecisionsClassifier(model="gemini-decision-2")`
- `OpenAIDecisionsClassifier(model="gpt-6-luna")`
- `TypesafeDecisionsClassifier(model="jev-latest")`
- `LlmClassifier(model=...)`

```python
from litestar_mcp.agent import MockModelClient
from litestar_mcp.agent.classifiers import Binary, Choice, LlmClassifier

classifier = LlmClassifier(model=MockModelClient())
questions = {
    "route": Choice(labels=("billing", "support", "sales")),
    "urgent": Binary(threshold=0.7),
}
```

## Runtime Hooks, Sessions, and Environments (`litestar_mcp.agent.hooks`)

Attach `RuntimeHook` instances to `AgentRuntime` for guardrails, context hygiene, retries, and secondary-model consultation:

| Hook / Primitive | Purpose |
| --- | --- |
| `ClassifierToolGate` | Gates tool execution behind a `Classifier` policy check |
| `CompactionHook` | Compacts long histories (`max_messages=40`, `preserve_recent=6`, optional `summarizer`) |
| `ContextFilterHook` | Filters dynamic context or caps message history sent to models |
| `ModelConsultTool` | Exposes a secondary `ModelClient` as a callable consultation tool |
| `OutputScreeningHook` | Buffers streamed output (`buffer_chars=128`) and redacts flagged text |
| `ReflectAndRetryHook` | Retries recoverable turn failures (`max_retries=2`) with reflection feedback |
| `ToolCallIntegrityHook` | HMAC-signs tool-call payloads using a caller `secret` |
| `BufferedSessionStore` | Buffers session writes in memory over a backing `SessionStore` with `SessionSnapshot` |
| `LocalEnvironment` | Scoped workspace filesystem (`scope="session"`, `max_file_bytes=16_777_216`) |

## Graph Workflows and Durable Execution (`DynamicWorkflow`, `WorkflowEngine`, `DurableWorkflowEngine`)

`DynamicWorkflow` supports conditional routing (`Edge`, `DEFAULT_ROUTE`, `RouteDecision`, `add_edge`, `add_routes`), typed nodes (`ClassifierNode`, `JoinNode`, `ToolNode`), retries (`RetryConfig`), human-in-the-loop interrupts (`RequestInput`), event streaming (`WorkflowEngine.stream_run`), and resumption (`WorkflowEngine.resume_run`).

```python
from litestar_mcp.agent import (
    ClassifierNode,
    DynamicWorkflow,
    JoinNode,
    RetryConfig,
    WorkflowContext,
    WorkflowEngine,
)

workflow = DynamicWorkflow(name="triage-graph")


async def handle_billing(ctx: WorkflowContext) -> str:
    return f"billing:{ctx.state['ticket_id']}"


async def handle_support(ctx: WorkflowContext) -> str:
    return f"support:{ctx.state['ticket_id']}"


workflow.add_node("billing", handler=handle_billing, retry=RetryConfig(max_attempts=3))
workflow.add_node("support", handler=handle_support)
workflow.add_routes("classify", {"billing": "billing", "support": "support"}, default="support")
```

### Queued Agents & Durable Workflows (`litestar_mcp.queues`)

- `DurableWorkflowEngine(workflows, store_ttl_seconds=...)` persists run/node state in a Litestar `Store` (default TTL `max(86_400, run_timeout_seconds + watchdog headroom)`) and exposes `resume(run_id, inputs=...)` and `cancel(run_id, reason=...)` alongside `WorkflowStore.restore_interrupts`.
- `QueuedAgentChatController` sets `allow_client_dynamic_context = False` and aligns `enqueue_turn()` / `stream_turn()` owner keys via `ToolContext._resolve_user_id()` (including `user_id`, rejecting `bool`).
- `agent_turn_channel(turn_id, owner=owner_id)` isolates live turn channels per owner; `emit_agent_frame(channels, turn_id, frame, owner=owner_id)` awaits `channels.wait_published(...)` so short-lived queue jobs flush frames before exit.
- `QueueTaskExecutor(principal_loader=...)` fails closed when `owner_id` is set and `principal_loader` raises or returns `None`. When `QueuePlugin` defines `task_dependency_provider`, implicit `MCPConfig(tasks=None)` disables MCP tasks with a warning, and explicit `tasks=True` / `MCPTaskConfig()` raises `ImproperlyConfiguredException` (pass `tasks=False` or `tasks=MCPTaskConfig(executor="in_process")`).

## Protocol Bridges

- `agent_to_mcp(agent_or_group, path="/mcp", *, mode="catalog" | "tool", runtime=None)`: expose an `Agent` or `AgentGroup` as an MCP tool catalog (`"catalog"`) or as a single turn-executing tool (`"tool"`).
- `workflow_to_mcp(workflow, path="/mcp", *, engine=None)`: expose a `DynamicWorkflow` as an MCP tool endpoint.
- `a2a_to_tools(client_or_url, *, url_policy=...)`: wrap a remote A2A agent as local `Tool` objects for an `Agent` or `AgentGroup`.
- `mcp_to_tools(plugin)` / `discover_mcp_tools(...)`: convert local or remote MCP tools into agent `Tool` instances.
