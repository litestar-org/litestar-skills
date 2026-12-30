# Backends, Templates, Extensions, and Testing

- [Backend config defaults](#backend-config-defaults)
- [Backend notes](#backend-notes)
- [HTTP transports](#http-transports)
- [Amazon SES contract](#amazon-ses-contract)
- [Templates and serialization](#templates-and-serialization)
- [Optional extensions](#optional-extensions)
- [Lifecycle and event listeners](#lifecycle-and-event-listeners)
- [Exception hierarchy](#exception-hierarchy)
- [Testing](#testing)

## Backend config defaults

| Backend / Use | Config defaults | Extra |
| --- | --- | --- |
| Console / Tests | `backend="console"` or `backend="memory"` (`InMemoryBackend.outbox`) | None |
| `FileConfig` | `path="./emails"`, `format="eml"` (`"eml"` or `"text"`; else `ValueError`) | None |
| `SMTPConfig` | `host="localhost"`, `port=25`, `username=None`, `password=None`, `use_tls=False`, `use_ssl=False`, `timeout=30`, `local_hostname=None`, `validate_certs=True`, `oauth2_token_provider=None` | `smtp` |
| `GmailConfig` | `access_token=None`, `token_provider=None`, `user_id="me"`, `api_url="https://gmail.googleapis.com"`, `scopes=("https://www.googleapis.com/auth/gmail.send",)`, `delegated_user=None`, `create_draft=False`, `timeout=30`, `http_transport="httpx2"` | `httpx2` or `aiohttp` (+ `google` for ADC) |
| `ResendConfig` | `api_key=""`, `timeout=30`, `http_transport="httpx2"` | `httpx2` or `aiohttp` |
| `SendGridConfig` | `api_key=""`, `timeout=30`, `http_transport="httpx2"` | `httpx2` or `aiohttp` |
| `MailgunConfig` | `api_key=""`, `domain=""`, `region="us"`, `timeout=30`, `http_transport="httpx2"` | `httpx2` or `aiohttp` |
| `SESConfig` | `region="us-east-1"`, `aws_access_key_id=None`, `aws_secret_access_key=None`, `aws_session_token=None`, `endpoint_url=None`, `timeout=30`, `http_transport="httpx2"` | `ses` + `httpx2` or `aiohttp` |

## Backend notes

- **SMTP (`SMTPConfig`)**: `use_tls=True` runs STARTTLS after connecting; `use_ssl=True` uses implicit TLS. Use `local_hostname` for explicit EHLO domains, `validate_certs=False` only for local self-signed servers, and `oauth2_token_provider` (`TokenProvider`) for SASL `XOAUTH2` (requires `username`). Half-open sockets close if `starttls()`, `login()`, or `XOAUTH2` fails. `SMTPBackend.open()` suppresses `EmailAuthenticationError` when `fail_silently=True`, returning `0` from `send_messages()`.
- **File (`FileConfig`)**: Writes unique UTC-timestamped files via `anyio.to_thread.run_sync` and exclusive `"xb"` creation. `format="eml"` emits RFC 5322 bytes; `format="text"` matches `ConsoleBackend` byte-for-byte.
- **Console (`ConsoleBackend`)**: Accepts `stream: TextIO | None = None` directly and honors `fail_silently` on write errors (raising `EmailDeliveryError` when `False`).
- **Gmail (`GmailConfig`)**: Resolves tokens in order: `access_token`, sync/async `token_provider`, then Google ADC via `google-auth` (`ensure_google_auth()` runs in `__init__` only when both are `None`) with optional `delegated_user`. Empty tokens raise `EmailAuthenticationError`. `create_draft=True` POSTs `{"message": {"raw": ...}}` to `/gmail/v1/users/{user_id}/drafts`; otherwise `{"raw": ...}` to `/gmail/v1/users/{user_id}/messages/send`.
- **Resend / SendGrid / Mailgun**: `ResendBackend` preserves attachment content types; `SendGridBackend` sends `reply_to_list` for multiple `reply_to` addresses; `MailgunBackend` comma-joins `h:Reply-To` and switches to EU (`https://api.eu.mailgun.net`) for `region="eu"`.
- **Custom backends**: Subclass `BaseEmailBackend` and pass its dotted import path to `EmailConfig(backend=...)` or register a short name with `@email_backend("custom")`. Inspect or resolve backends with `list_backends()`, `get_backend_class()`, and `get_backend()`.

## HTTP transports

HTTP backends (`resend`, `sendgrid`, `mailgun`, `ses`, `gmail`) default to `http_transport="httpx2"` and also accept `"aiohttp"` or a custom `HTTPTransport` class (`litestar_email.transports` exports `HTTPTransport`, `HTTPResponse`, `Httpx2Transport`, `Httpx2Response`, `AiohttpTransport`, `AiohttpResponse`, `get_transport`).

- Passing `http_transport="httpx"` raises `ValueError`.
- `http_transport="aiohttp"` validates availability in backend `__init__` and reads response bodies inside `async with session.post(...)`; mock `session.post` as an async context manager in tests.
- Use `Httpx2Transport(transport=httpx2.MockTransport(...))` for offline HTTP tests.

## Amazon SES contract

- Calls SES v2 `/v2/email/outbound-emails` (default `https://email.<region>.amazonaws.com`, overridden by `endpoint_url`).
- Encodes once with `msgspec.json.encode` and signs exact bytes with botocore SigV4 (explicit keys if both `aws_access_key_id` and `aws_secret_access_key` are set, else botocore's default chain; missing credentials raise `EmailAuthenticationError`).
- Uses `Content.Simple` for plain/HTML messages (`ReplyToAddresses` included).
- Switches automatically to `Content.Raw` MIME (`include_bcc=False`, recipients still in `Destination`, `Reply-To` in MIME headers) when `attachments` or `headers` is non-empty.
- Raises `EmailDeliveryError` when both text `body` and `text/html` alternative are empty.
- Always propagates `EmailRateLimitError` (`429`) and `EmailAuthenticationError` (`401`/`403`), even with `fail_silently=True` (same across all HTTP backends).

## Templates and serialization

`TemplateRenderer` and `html_to_text` are exported from `litestar_email` and registered in `EmailConfig.signature_namespace`:

```python
from pathlib import Path

from litestar_email import TemplateRenderer

renderer = TemplateRenderer(
    Path("templates"),
    aliases={"local.verify": "verify_email"},
    url_keys={"VERIFY_URL"},
    defaults={"APP_NAME": "Example App"},
    strict=True,
)
message = renderer.render_message(
    "local.verify",
    to="user@example.com",
    subject="Verify your email",
    context={"USER_NAME": "Ada", "VERIFY_URL": "https://app.example.com/verify"},
)
```

- Escapes `{{PLACEHOLDER}}` values with `html.escape(..., quote=True)`.
- Rejects `url_keys` values that are not absolute `http`/`https` URLs with a host (`ValueError`).
- Raises `KeyError` for missing keys when `strict=True`, or emits `{{MISSING:<KEY>}}` when `strict=False`.
- Generates plain-text fallback with `html_to_text()` when `text_body` is omitted; call `renderer.clear_cache()` after changing templates on disk.
- `EmailMessage.to_dict()` / `from_dict()` emit JSON-safe dicts with base64-encoded attachments; `EmailMultiAlternatives` round-trips `html_body` without duplicating `(html_body, "text/html")` in `alternatives`.

## Optional extensions

- **Dishka** (`[dishka]`, `litestar_email.extensions.dishka`): `EmailProvider(config, *, renderer=None)` provides `EmailConfig` (and optional `TemplateRenderer`) at `Scope.APP` and a managed `EmailService` at `Scope.REQUEST`.
- **Queues** (`[queues]`, `litestar_email.extensions.queues`): `create_send_email_task(config, *, name=DEFAULT_EMAIL_TASK_NAME, queue=DEFAULT_EMAIL_QUEUE, retries=DEFAULT_EMAIL_RETRIES, retry_backoff=None, unique_by=None)` and `await enqueue_email(email_task, message, *, key=None, **enqueue_kwargs)`. Defaults: `"email.send"`, `"emails"`, `retries=3`, exponential backoff (`initial_delay=2.0`, `multiplier=2.0`, `max_delay=120.0`). Maps `EmailAuthenticationError` to `NonRetryableError`.
- **Security** (`[security]`, `litestar_email.extensions.security`): `SecurityEmailDispatcher(renderer, *, mailer=None, enqueue=None, subjects=None, url_builders=None, default_subject="Security notification", from_email=None, reply_to=None)` provides `build_message()` and `await dispatch()` for `NotificationCommand`, with default subjects for `"local.verify"` and `"local.recovery"`.

## Lifecycle and event listeners

`EmailPlugin` subclasses `litestar.plugins.InitPlugin`. `on_app_init()` registers `config.dependencies` under `email_service_dependency_key`, all 13 `config.signature_namespace` entries, and `config` under `email_service_state_key` in `app.state`. Inside request DI or `async with config.provide_service() as mailer:` (`AsyncServiceProvider`), the backend opens lazily on the first non-empty send and closes on exit even when exceptions occur. `EmailConfig(enabled=False)` returns `0` without opening a backend.

```python
from litestar import Litestar, Request, get
from litestar.events import listener
from litestar.params import FromPath
from litestar_email import EmailConfig, EmailMessage, EmailPlugin

email_config = EmailConfig(backend="memory", from_email="noreply@example.com")


@get("/register/{email:str}")
async def register(email: FromPath[str], request: Request) -> dict[str, str]:
    request.app.emit("user.registered", email)
    return {"status": "queued"}


@listener("user.registered")
async def on_user_registered(email: str) -> None:
    async with email_config.provide_service() as mailer:
        await mailer.send_message(
            EmailMessage(subject="Welcome", body="Thanks for signing up.", to=[email]),
        )


app = Litestar(
    route_handlers=[register],
    listeners=[on_user_registered],
    plugins=[EmailPlugin(config=email_config)],
)
```

## Exception hierarchy

```text
EmailError
├── EmailBackendError
├── EmailDeliveryError
│   ├── EmailConnectionError
│   ├── EmailAuthenticationError
│   └── EmailRateLimitError
└── MissingDependencyError (also inherits ImportError)
```

- HTTP `429` -> `EmailRateLimitError` (`retry_after` parsed from RFC 9110 `Retry-After` seconds or HTTP-date); `401`/`403` -> `EmailAuthenticationError`; other `>=400` -> `EmailDeliveryError`.
- `MissingDependencyError` suggests both `pip install litestar-email[<extra>]` and `pip install <package>`.
- `litestar_email.typing` exposes lazy `*_INSTALLED` flags (`HTTPX2_INSTALLED`, `GOOGLE_AUTH_INSTALLED`, etc.); `litestar_email.utils` exports `ensure_botocore`, `ensure_google_auth`, `ensure_httpx2`.
- Catch `EmailRateLimitError`, `EmailAuthenticationError`, and `EmailConnectionError` before `EmailDeliveryError`, logging only `type(exc).__name__`.

## Testing

`InMemoryBackend.outbox` is class-level and shared across instances; clear it around every test:

```python
from collections.abc import Iterator

import pytest
from litestar_email import EmailConfig, EmailMessage, InMemoryBackend


@pytest.fixture(autouse=True)
def clear_email_outbox() -> Iterator[None]:
    InMemoryBackend.clear()
    yield
    InMemoryBackend.clear()


@pytest.mark.anyio
async def test_welcome_email() -> None:
    config = EmailConfig(backend="memory", from_email="test@example.com")
    async with config.provide_service() as mailer:
        sent = await mailer.send_message(
            EmailMessage(subject="Welcome", body="Thanks.", to=["user@example.com"]),
        )
    assert sent == 1
    assert [m.subject for m in InMemoryBackend.outbox] == ["Welcome"]
```

For offline HTTP backend tests, subclass `Httpx2Transport` around `httpx2.MockTransport`:

```python
import httpx2
from litestar_email import ResendBackend, ResendConfig
from litestar_email.transports import Httpx2Transport


class MockResendTransport(Httpx2Transport):
    def __init__(self) -> None:
        super().__init__(
            transport=httpx2.MockTransport(
                lambda _req: httpx2.Response(200, json={"id": "msg_123"}),
            )
        )


backend = ResendBackend(ResendConfig(api_key="re_test", http_transport=MockResendTransport))
```

Use `EmailConfig(backend=FileConfig(path=tmp_path))` when verifying rendered `.eml` or `.txt` files.
