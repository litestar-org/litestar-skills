# litestar-vite — Advanced Inertia Patterns

- [Precognition Validation](#precognition-validation)
- [Automatic Exception Handling & Error Bags](#automatic-exception-handling--error-bags)
- [History Encryption & Version Conflicts](#history-encryption--version-conflicts)
- [Request Inspection (InertiaRequest)](#request-inspection-inertiarequest)
- [SSR Resilience & Circuit Breaker](#ssr-resilience--circuit-breaker)
- [Authenticated Controller & Page Example](#authenticated-controller--page-example)

See [inertia.md](inertia.md) for core setup and [inertia-deferred-and-merge-props.md](inertia-deferred-and-merge-props.md) for prop wrappers.

## Precognition Validation

Enable `InertiaConfig(precognition=True)` and decorate form handlers with `@precognition`:

1. Client sends `Precognition: true` (optionally `Precognition-Validate-Only: name,email`).
2. Valid DTOs return `204 No Content` with `Precognition-Success: true` (`PrecognitionResponse`) without executing the handler body.
3. Invalid DTOs return `422` with `Precognition: true` and `{ message, errors: Record<string, string[]> }`. `normalize_validation_errors()` handles `Enum` error codes, `ValidationException.extra`, and bracketed array-index keys (normalized to dot paths like `items.0.name`).

```python
from litestar import Request, post
from litestar.params import JSONBody
from litestar_vite.inertia import InertiaConfig, InertiaRedirect, precognition

inertia_config = InertiaConfig(precognition=True)


@post("/projects")
@precognition
async def create_project(data: JSONBody[ProjectCreateDTO], request: Request) -> InertiaRedirect:
    await project_service.create(data)
    return InertiaRedirect(request, "/projects")
```

Client helpers from `litestar-vite-plugin/inertia-helpers`: `PrecognitionHeaders`, `isPrecognitionSuccess`, `isPrecognitionError`, `extractPrecognitionErrors`, `PrecognitionValidationErrors`, and `PrecognitionFormConfig`.

## Automatic Exception Handling & Error Bags

`exception_to_http_response` handles `Exception`, `HTTPException`, and installed repository errors (`AdvancedAlchemyRepositoryError`, `SQLSpecRepositoryError`):

- `ValidationException` (422), `HTTP_400_BAD_REQUEST`, and `PermissionDeniedException` (403) on Inertia routes flash the detail (`category="error"`), extract field errors via `error(request, field, message)`, and return `InertiaBack(request)`.
- **`X-Inertia` 5xx masking**: Honors `X-Inertia: true` even on plain `Request` objects. When `app.debug=False`, 5xx errors log server-side and mask responses to `"Internal Server Error"` (omitting `extra`).
- **Scoped error bags**: `X-Inertia-Error-Bag: createUser` namespaces errors under `props["errors"]["createUser"]`.
- `NotAuthorizedException` (401) redirects to `redirect_unauthorized_to` (appending `?error=` without a writable session); `NotFoundException` (404/405) redirects to `redirect_404`.

## History Encryption & Version Conflicts

- **History encryption**: Set `InertiaConfig(encrypt_history=True)` or `InertiaResponse(..., encrypt_history=True)`. Clear state on login/logout via `clear_history(request)` or `InertiaResponse(..., clear_history=True)`.
- **Asset version conflicts (`409`)**: Responses carry `X-Inertia-Version`. Stale `GET` visits return `409 Conflict` + `X-Inertia-Location` for full reload; mutations continue so payloads are not lost.

```python
from litestar import Request, get, post
from litestar_vite.inertia import InertiaBack, InertiaResponse, clear_history


@post("/logout")
async def logout(request: Request) -> InertiaBack:
    clear_history(request)
    return InertiaBack(request)


@get("/login", component="Auth/Login")
async def login_page() -> InertiaResponse:
    return InertiaResponse(content={}, clear_history=True)
```

## Request Inspection (InertiaRequest)

| Property | Type | Meaning |
| --- | --- | --- |
| `is_inertia` | `bool` | `X-Inertia: true` header present |
| `inertia_enabled` | `bool` | Route handler defines `component=` / `page=` |
| `inertia_version` | `str \| None` | `X-Inertia-Version` value |
| `is_partial_render` | `bool` | Partial component matches route and filter headers present |
| `partial_keys` / `partial_except_keys` | `set[str]` | `X-Inertia-Partial-Data` / `X-Inertia-Partial-Except` |
| `except_once_props_keys` / `reset_keys` | `set[str]` | `X-Inertia-Except-Once-Props` / `X-Inertia-Reset` |
| `error_bag` | `str \| None` | `X-Inertia-Error-Bag` |
| `merge_intent` | `str \| None` | `"append"` or `"prepend"` from `X-Inertia-Infinite-Scroll-Merge-Intent` |
| `is_precognition` / `precognition_validate_only` | `bool` / `set[str]` | Precognition headers |

## SSR Resilience & Circuit Breaker

```python
from litestar_vite import InertiaConfig, InertiaSSRConfig

inertia = InertiaConfig(
    ssr=InertiaSSRConfig(
        enabled=True,
        timeout=2.0,
        target_selector="#app",
        fallback_to_client=True,
        circuit_breaker_enabled=True,
        circuit_breaker_failure_threshold=3,
        circuit_breaker_reset_timeout=30.0,
    )
)
```

- **Dev**: `TCPStreamIPCTransport` calls `/__litestar_ssr__` (`litestarViteSsrPlugin` using Vite 7+ `ModuleRunner`).
- **Prod**: `resolve_ssr_transport(config, ssr_config)` honors `RuntimeConfig.ssr_transport`: `"stdio"` spawns `StdioIPCTransport` (`InertiaSSRConfig.command` or `resolve_ssr_command`), `"wasm"` runs in-process QuickJS `WasmIPCTransport` (`litestar-vite[wasm]`, raising `IPCWorkerCrashError` on unsettled promises or resource exhaustion), `"auto"` picks `stdio` when available and otherwise `wasm`.
- **Slots**: `inject_inertia_ssr_tags` replaces `<!--inertia-head-->`, `<!--inertia-body-->` / `<!--inertia-->`, and `@inertiaHead` / `@inertia`, falling back to `#app`.

## Authenticated Controller & Page Example

```python
from litestar import Controller, Request, get, post
from litestar_vite.inertia import InertiaBack, error, flash


class ProjectsController(Controller):
    path = "/projects"
    guards = [requires_active_user]

    @get("/", component="projects/Index")
    async def index(self, projects_service: ProjectService, request: Request) -> dict[str, list[Project]]:
        return {"projects": await projects_service.list_for_user(request.user.id)}

    @post("/")
    async def create(self, data: ProjectCreate, projects_service: ProjectService, request: Request) -> InertiaBack:
        if await projects_service.exists(name=data.name, owner_id=request.user.id):
            error(request, "name", "You already have a project with this name.")
            return InertiaBack(request)
        await projects_service.create(data, owner_id=request.user.id)
        flash(request, "Project created.", category="success")
        return InertiaBack(request)
```

```tsx
import { router, useForm, usePage } from "@inertiajs/react"
import type { Project } from "@/generated/api"

export default function ProjectsIndex() {
  const { props: { projects }, flash } = usePage<{ projects: Project[] }>()
  const { data, setData, post, processing, errors, reset } = useForm({ name: "" })
  return (
    <>
      {flash.success?.map((msg, i) => <div key={i}>{msg}</div>)}
      <form onSubmit={(e) => { e.preventDefault(); post("/projects", { onSuccess: () => reset() }) }}>
        <input value={data.name} onChange={(e) => setData("name", e.target.value)} />
        {errors.name && <span>{errors.name}</span>}
        <button disabled={processing}>Create</button>
      </form>
      <button onClick={() => router.reload({ only: ["projects"] })}>Refresh</button>
      <ul>{projects.map((p) => <li key={p.id}>{p.name}</li>)}</ul>
    </>
  )
}
```
