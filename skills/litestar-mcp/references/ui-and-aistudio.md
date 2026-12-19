# A2UI v1.0 Surfaces and AI Studio Export

## Enabling A2UI on MCP (`litestar_mcp.mcp.ui`)

Enable declarative A2UI v1.0 UI rendering by setting `MCPConfig(a2ui=A2UIConfig())` (or `a2ui=True`). `litestar-mcp` advertises the `org.a2ui/ui` extension (`A2UI_EXTENSION`), uses `application/a2ui+json` (`A2UI_MIME_TYPE`), and registers reserved action/error/function handlers (`A2UI_RESERVED_TOOLS`).

### Declarative Builder (`UISurface` & `register_dual_ui_surface`)

Build portable UI surfaces from typed components (`UISurface`, `Card`, `Column`, `Row`, `Text`, `Button`, `Form`, `Input`, `Table`, `Chart`, `DataBinding`, `CallMcpToolAction`, `EventAction`) and return them from tools with `a2ui_tool_meta(...)` and `a2ui_tool_result(...)`:

```python
from litestar import Litestar, get
from litestar_mcp import (
    A2UIConfig,
    LitestarMCP,
    MCPConfig,
    MCPToolResult,
    UISurface,
    a2ui_tool_meta,
    a2ui_tool_result,
    mcp_tool,
)
from litestar_mcp.mcp.ui.builder import (
    Button,
    CallMcpToolAction,
    Card,
    Text,
    register_dual_ui_surface,
)

status_surface = UISurface(
    "service-status",
    root=Card(
        id="status-card",
        title="Inventory Service",
        children=(
            Text(id="summary", text="All queues healthy.", variant="body"),
            Button(
                id="refresh-btn",
                label="Refresh",
                action=CallMcpToolAction(name="get_status"),
            ),
        ),
    ),
    title="Service Status",
)


@get("/status")
@mcp_tool(
    name="get_status",
    description="Return current service status with an A2UI summary card.",
    meta=a2ui_tool_meta(resource_uri="a2ui://service-status"),
)
async def get_status() -> MCPToolResult:
    """Return an A2UI surface alongside a plain text fallback."""
    return a2ui_tool_result(
        status_surface.to_a2ui_messages(),
        text_fallback="Inventory Service: All queues healthy.",
        structured_content={"healthy": True},
    )


plugin = LitestarMCP(MCPConfig(name="UI MCP", a2ui=A2UIConfig()))
register_dual_ui_surface(plugin, status_surface)
app = Litestar(route_handlers=[get_status], plugins=[plugin])
```

- Always provide a concise `text_fallback` to `a2ui_tool_result(...)` so non-UI MCP clients still receive complete information.
- `register_dual_ui_surface(target, surface, *, a2ui_uri=None, mcp_app_uri=None, include_data_model=False)` registers both A2UI JSON and MCP App UI resource endpoints from a single `UISurface`.
- `A2UIConfig` accepts `action_handler`, `error_handler`, `call_function_handler`, and `function_response_handler` callbacks for interactive client events, plus `supported_catalog_ids` and `accepts_inline_catalogs=False`.

## A2UI Over A2A (`litestar_mcp.a2a.a2ui`)

When bridging an agent via `LitestarA2A` / `agent_to_a2a`, configure `A2AConfig(a2ui=A2AA2UIConfig())` to advertise `A2UI_A2A_EXTENSION` on the agent card and encode/decode A2UI data parts (`encode_a2ui_data_part`, `decode_a2ui_data_part`, `is_a2ui_data_part`, `extract_a2a_a2ui_capabilities`, `extract_a2a_a2ui_data_model`).

## AI Studio Export (`litestar_mcp.mcp.ui.aistudio`)

Generate a runnable AI Studio starter project inspecting a Litestar app's MCP tools and UI surfaces via CLI (`litestar mcp export-aistudio`) or Python:

```python
from pathlib import Path

from litestar import Litestar
from litestar_mcp import export_aistudio_project
from litestar_mcp.mcp.ui.aistudio import AIStudioExportConfig, inspect_app_for_aistudio


def export_starter(app: Litestar, output_dir: Path) -> None:
    """Inspect MCP surfaces and write an AI Studio starter project."""
    spec = inspect_app_for_aistudio(app)
    export_aistudio_project(app, output_dir, config=AIStudioExportConfig(app_name=spec.app_name))
```
