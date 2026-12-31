# Agents, Providers, Classifiers, Hooks, and Graph Workflows

Contents:

- [Agents and AgentGroup](#agents-and-agentgroup)
- [Streaming httpx2 Model Providers](#streaming-httpx2-model-providers)
- [Structured Classifiers](#structured-classifiers)
- [Runtime Hooks, Sessions, and Environments](#runtime-hooks-sessions-and-environments)
- [Graph Workflows and Queued Execution](#graph-workflows-and-queued-execution)
- [Protocol Bridges](#protocol-bridges)

## Agents and AgentGroup

`Agent` supports `mode="chat" | "task" | "single_turn"`, typed `input_schema` and `output_schema`, `generation_options: GenerationOptions | None`, and `agent.as_tool()` (task mode finishes via `FINISH_TASK_TOOL_NAME`). `AgentGroup` adds `delegation_mode` to choose handoff vs tool-style specialist delegation. Multimodal inputs use `ContentPart`.

## Streaming httpx2 Model Providers

All streaming providers (`litestar_mcp.agent.providers`) share `ProviderTransport` (streaming-safe `httpx2.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)`), support `aclose()`, `ServiceTier`, `ModelCapabilities`, `GenerationOptions`, and `FallbackModelProvider(models=[...], on_failover=...)` (fails over on `429`/`500`/`502`/`503`/`504`/`529` and connect errors before first delta). Use `MockModelClient` in tests.

| Provider / Client | Default Model | Notes |
| --- | --- | --- |
| `GoogleProvider` / `GoogleGenAIClient` | `"gemini-4-hydrogen"` | `GoogleProvider` uses `httpx2`; `GoogleGenAIClient` uses `google-genai` extra |
| `AnthropicProvider` | `"claude-sonnet-5-5"` | Supports `AnthropicThinking` and `AnthropicOutputConfig` |
| `BedrockProvider` | `"global.anthropic.claude-sonnet-5-5"` | Restricts ambient AWS creds to official `bedrock-runtime` endpoints |
| `OpenAIProvider` / `AzureOpenAIProvider` | `"gpt-6.2-sol"` (OpenAI) / deployment-scoped | Supports `OpenAIReasoning` |
| `OpenRouterProvider` | `"google/gemini-4-hydrogen"` | Multi-vendor gateway |
| `OllamaProvider` | `"gemma4"` | Local Ollama server |
| `OpenAICompatibleProvider` | Profile-scoped (`xai`: `"grok-4.7"`, `deepseek`: `"deepseek-flash"`, `groq`: `"openai/gpt-oss-120b"`) | `vllm` requires an explicit model |

- `AnthropicProvider`, `OpenAIProvider`, and `BedrockProvider` reject duplicate or empty `call_id`s and ignore explicit `null` usage delta fields.
- `GoogleProvider` marks `MAX_TOKENS` as incomplete across streaming, non-streaming, and deferred responses: it yields the final usage delta, withholds partial tool calls and replay state, then raises `ProviderStreamError(..., finish_reason="MAX_TOKENS")`.

## Structured Classifiers

Use typed question specs (`Choice`, `Binary`, `Score`, `RefusalAnswer`) in `litestar_mcp.agent.classifiers`:

- `GeminiDecisionsClassifier(model="gemini-decision-2")`
- `OpenAIDecisionsClassifier(model="gpt-6-luna")`
- `TypesafeDecisionsClassifier(model="jev-latest")`
- `LlmClassifier(model=...)`

`ClassifierResponse` exposes optional `thought_tokens` and `finish_reason`. `LlmClassifier.classify()` populates both (adding `thought_tokens` to `raw_usage` when reported) and raises `ProviderStreamError` on `MAX_TOKENS`, `max_tokens`, or `length` truncation instead of generic JSON parse errors.

```python
from litestar_mcp.agent import MockModelClient
from litestar_mcp.agent.classifiers import Binary, Choice, LlmClassifier

classifier = LlmClassifier(model=MockModelClient())
questions = {
    "route": Choice(labels=("billing", "support", "sales")),
    "urgent": Binary(threshold=0.7),
}
```

## Runtime Hooks, Sessions, and Environments

Attach `RuntimeHook` instances (`litestar_mcp.agent.hooks`) to `AgentRuntime`:

| Primitive | Purpose |
| --- | --- |
| `ClassifierToolGate` | Gates tool calls behind a `Classifier` policy check |
| `CompactionHook` | Compacts long histories (`max_messages=40`, `preserve_recent=6`) |
| `ContextFilterHook` | Filters dynamic context or caps history sent to models |
| `ModelConsultTool` | Exposes a secondary `ModelClient` as a consultation tool |
| `OutputScreeningHook` | Buffers streamed output (`buffer_chars=128`) and redacts flagged text |
| `ReflectAndRetryHook` | Retries recoverable failures (`max_retries=2`) with reflection feedback |
| `ToolCallIntegrityHook` | HMAC-signs tool-call payloads using a caller `secret` |
| `BufferedSessionStore` | Buffers session writes over a backing `SessionStore` with `SessionSnapshot` |
| `LocalEnvironment` | Scoped workspace filesystem (`scope="session"`, `max_file_bytes=16_777_216`) |

## Graph Workflows and Queued Execution

`DynamicWorkflow` supports conditional routing (`Edge`, `DEFAULT_ROUTE`, `RouteDecision`, `add_edge`, `add_routes`), typed nodes (`ClassifierNode`, `JoinNode`, `ToolNode`), retries (`RetryConfig`), interrupts (`RequestInput`), streaming (`WorkflowEngine.stream_run`), and resumption (`WorkflowEngine.resume_run`).

```python
from litestar_mcp.agent import DynamicWorkflow, RetryConfig, WorkflowContext

workflow = DynamicWorkflow(name="triage-graph")


async def handle_billing(ctx: WorkflowContext) -> str:
    return f"billing:{ctx.state['ticket_id']}"


async def handle_support(ctx: WorkflowContext) -> str:
    return f"support:{ctx.state['ticket_id']}"


workflow.add_node("billing", handler=handle_billing, retry=RetryConfig(max_attempts=3))
workflow.add_node("support", handler=handle_support)
workflow.add_routes("classify", {"billing": "billing", "support": "support"}, default="support")
```

For durable execution (`litestar_mcp.queues`):

- `DurableWorkflowEngine(workflows, store_ttl_seconds=...)` persists run/node state in a Litestar `Store` and exposes `resume(run_id, inputs=...)`, `cancel(run_id, reason=...)`, and `WorkflowStore.restore_interrupts`.
- `QueuedAgentChatController` sets `allow_client_dynamic_context = False` and aligns owner keys via `ToolContext._resolve_user_id()` (rejects `bool`).
- `agent_turn_channel(turn_id, owner=owner_id)` isolates live turn channels; `emit_agent_frame(...)` awaits `channels.wait_published(...)`.
- `QueueTaskExecutor(principal_loader=...)` fails closed when `owner_id` is set and `principal_loader` raises or returns `None`.

## Protocol Bridges

- `agent_to_mcp(agent_or_group, path="/mcp", *, mode="catalog" | "tool", runtime=None)`: expose as a tool catalog or single turn-executing tool.
- `workflow_to_mcp(workflow, path="/mcp", *, engine=None)`: expose a `DynamicWorkflow` as an MCP tool endpoint.
- `a2a_to_tools(client_or_url, *, url_policy=...)`: wrap a remote A2A agent as local `Tool` objects without forcing `A2A-Version: 1.0` so the SDK negotiates the version from the remote card.
- `mcp_to_tools(plugin)` / `discover_mcp_tools(...)`: convert local or remote MCP tools into agent `Tool` instances.
