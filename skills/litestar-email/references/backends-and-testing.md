# Litestar Email — Backends, SES, Gmail, Templates, Extensions, and Testing

## Pick a Backend

| Existing project constraint | Configuration | Extra |
| --- | --- | --- |
| Local output only | `backend="console"` | None |
| Unit or integration tests | `backend="memory"` | None |
| Local `.eml` or `.txt` files | `backend=FileConfig(...)` | None |
| SMTP server, Mailpit, Workspace relay | `backend=SMTPConfig(...)` | `smtp` |
| Gmail REST API v1 (send or drafts) | `backend=GmailConfig(...)` | `httpx2` or `aiohttp` (+ `google` for ADC) |
| Existing Resend account | `backend=ResendConfig(...)` | `httpx2` or `aiohttp` |
| Existing SendGrid account | `backend=SendGridConfig(...)` | `httpx2` or `aiohttp` |
| Existing Mailgun account | `backend=MailgunConfig(...)` | `httpx2` or `aiohttp` |
| Existing AWS SES setup | `backend=SESConfig(...)` | `ses` + `httpx2` or `aiohttp` |
| Project-owned backend | Registered name or backend-class import path | Project-specific |

Backend config fields and defaults:

| Config | Fields and defaults |
| --- | --- |
| `FileConfig` | `path="./emails"`, `format="eml"` (`"eml"` or `"text"`, invalid values raise `ValueError`) |
| `SMTPConfig` | `host="localhost"`, `port=25`, `username=None`, `password=None`, `use_tls=False`, `use_ssl=False`, `timeout=30`, `local_hostname=None`, `validate_certs=True`, `oauth2_token_provider=None` |
| `GmailConfig` | `access_token=None`, `token_provider=None`, `user_id="me"`, `api_url="https://gmail.googleapis.com"`, `scopes=("https://www.googleapis.com/auth/gmail.send",)`, `delegated_user=None`, `create_draft=False`, `timeout=30`, `http_transport="httpx2"` |
| `ResendConfig` | `api_key=""`, `timeout=30`, `http_transport="httpx2"` |
| `SendGridConfig` | `api_key=""`, `timeout=30`, `http_transport="httpx2"` |
| `MailgunConfig` | `api_key=""`, `domain=""`, `region="us"`, `timeout=30`, `http_transport="httpx2"` |
| `SESConfig` | `region="us-east-1"`, `aws_access_key_id=None`, `aws_secret_access_key=None`, `aws_session_token=None`, `endpoint_url=None`, `timeout=30`, `http_transport="httpx2"` |

### Backend Details

- **SMTP (`SMTPConfig`)**: `use_tls=True` performs STARTTLS after connecting; `use_ssl=True` uses implicit TLS. Set `local_hostname` for explicit EHLO domains (such as Google Workspace SMTP Relay on `smtp-relay.gmail.com:587`), `validate_certs=False` only for local self-signed dev servers, and `oauth2_token_provider` (`TokenProvider`) for SASL `XOAUTH2` (requires `username`). Half-open sockets close when `starttls()`, `login()`, or `XOAUTH2` fails; `send_messages()` returns `0` when `open()` suppresses a failure under `fail_silently=True`.
- **File (`FileConfig`)**: Writes unique UTC-timestamped, monotonically numbered files using `anyio.to_thread.run_sync` and exclusive `"xb"` creation. `format="eml"` writes RFC 5322 bytes (`email.policy.SMTP`); `format="text"` uses the shared `render_text_message()` helper matching `ConsoleBackend` byte-for-byte.
- **Console (`ConsoleBackend`)**: Accepts `stream: TextIO | None = None` when instantiated directly and honors `fail_silently` on stream write failures (raising `EmailDeliveryError` when `fail_silently=False`).
- **Gmail (`GmailConfig`)**: Resolves OAuth2 bearer tokens in order: static `access_token`, sync/async `token_provider`, then Google Application Default Credentials via `google-auth` (`[google]` extra) with optional Workspace domain-wide delegation (`delegated_user`). Empty tokens raise `EmailAuthenticationError`. `ensure_google_auth()` runs in `__init__` only when both `access_token` and `token_provider` are `None`. `create_draft=True` POSTs `{"message": {"raw": ...}}` to `/gmail/v1/users/{user_id}/drafts`; otherwise `{"raw": ...}` to `/gmail/v1/users/{user_id}/messages/send`.
- **Resend / SendGrid / Mailgun**: `ResendBackend` preserves attachment `content_type`; `SendGridBackend` emits `reply_to_list` for multiple `reply_to` addresses; `MailgunBackend` comma-joins `h:Reply-To` and selects EU (`https://api.eu.mailgun.net`) when `region="eu"`.
- **Custom backends**: Subclass `BaseEmailBackend` and either pass its dotted import path to `EmailConfig(backend="my_app.email.CustomBackend")` or register a short name with `@email_backend("custom")`. Inspect registered names with `list_backends()` and resolve classes or instances with `get_backend_class()` or `get_backend()`.

## HTTP Transports (`httpx2` & `aiohttp`)

HTTP API backends (`resend`, `sendgrid`, `mailgun`, `ses`, `gmail`) share `_HTTPAPIBackend` and default to `http_transport="httpx2"`. Because Litestar 2.x bundles legacy `httpx` rather than `httpx2`, install `litestar-email[httpx2]` (or `litestar-email[aiohttp]`).

- `http_transport` accepts `"httpx2"`, `"aiohttp"`, or a custom `HTTPTransport` class (`from litestar_email.transports import HTTPTransport, HTTPResponse, Httpx2Transport, Httpx2Response, AiohttpTransport, AiohttpResponse, get_transport`).
- Passing `http_transport="httpx"` raises `ValueError` (the legacy transport and extra were removed in `0.5.0` without aliases).
- `http_transport="aiohttp"` validates availability in backend `__init__` (not `open()`), encodes Basic Auth headers directly, and reads response bodies inside `async with session.post(...)` to release pooled connections immediately. Tests mocking `session.post` must return an async context manager.
- `Httpx2Transport(transport=httpx2.MockTransport(...))` injects an `httpx2.AsyncBaseTransport` for offline tests.

## Amazon SES Contract

The `0.5.1` SES backend:

- calls SES API v2 `/v2/email/outbound-emails` (default `https://email.<region>.amazonaws.com`, overridden by `SESConfig.endpoint_url`);
- encodes payloads once via `msgspec.json.encode` and signs the exact bytes with botocore SigV4;
- uses explicit `SESConfig` credentials when both `aws_access_key_id` and `aws_secret_access_key` are set (with optional `aws_session_token`), otherwise botocore's default credential chain (missing credentials raise `EmailAuthenticationError`);
- sends `Content.Simple` for plain/HTML messages (with `to`, `cc`, `bcc`, first `text/html` alternative, and `ReplyToAddresses`);
- switches automatically to `Content.Raw` RFC 5322 MIME (`include_bcc=False`, recipients still in `Destination`, `Reply-To` carried in MIME headers) whenever `message.attachments` or `message.headers` is non-empty;
- rejects messages with neither a non-empty text `body` nor a `text/html` alternative (`EmailDeliveryError`);
- always propagates `EmailRateLimitError` (`429`) and `EmailAuthenticationError` (`401`/`403`), even when `fail_silently=True` (same across Resend, SendGrid, Mailgun, and Gmail).

## Templates & Message Serialization

`TemplateRenderer` and `html_to_text` are exported from top-level `litestar_email` and registered in `EmailConfig.signature_namespace`:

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

- Substitutes `{{PLACEHOLDER}}` values escaped with `html.escape(..., quote=True)`.
- Validates keys in `url_keys` as absolute `http` or `https` URLs with a non-empty host (`ValueError` otherwise).
- Raises `KeyError` on missing keys when `strict=True`, or emits `{{MISSING:<KEY>}}` when `strict=False`.
- Generates plain-text fallback via `html_to_text()` when `text_body` is omitted; call `renderer.clear_cache()` after editing template files on disk.
- `EmailMessage.to_dict()` / `EmailMessage.from_dict()` produce JSON-safe mappings with base64-encoded binary attachments. `EmailMultiAlternatives` preserves `html_body` without duplicating `(html_body, "text/html")` in `alternatives`.

## Optional Extensions (`litestar_email.extensions`)

- **Dishka (`[dishka]`, `litestar_email.extensions.dishka`)**: `EmailProvider(config, *, renderer=None)` provides `EmailConfig` (and optional `TemplateRenderer`) at `Scope.APP` and a managed `EmailService` at `Scope.REQUEST`.
- **Queues (`[queues]`, `litestar_email.extensions.queues`)**: `create_send_email_task(config, *, name=DEFAULT_EMAIL_TASK_NAME, queue=DEFAULT_EMAIL_QUEUE, retries=DEFAULT_EMAIL_RETRIES, retry_backoff=None, unique_by=None)` and `await enqueue_email(email_task, message, *, key=None, **enqueue_kwargs)`. Defaults: `name="email.send"`, `queue="emails"`, `retries=3`, exponential backoff (`initial_delay=2.0`, `multiplier=2.0`, `max_delay=120.0`). Maps `EmailAuthenticationError` to `NonRetryableError`.
- **Security (`[security]`, `litestar_email.extensions.security`)**: `SecurityEmailDispatcher(renderer, *, mailer=None, enqueue=None, subjects=None, url_builders=None, default_subject="Security notification", from_email=None, reply_to=None)` adapts `NotificationCommand` via `build_message(notification, *, extra_context=None)` and `await dispatch(notification, *, mailer=None, extra_context=None)`. Ships default subjects for `"local.verify"` and `"local.recovery"` and injects `ACTION_URL`, `DESTINATION`, `EXPIRES_AT`, `EXPIRES_HOURS`, `EXPIRES_MINUTES`, `RETURN_URL`, `TOKEN`, `VERIFICATION_URL`, and `RESET_URL`.

## Service Lifecycle, DI, & Event Listeners

- `EmailPlugin` subclasses `litestar.plugins.InitPlugin`. `on_app_init()` registers `config.dependencies` (`Provide(self._provide_service_dependency)` yielding a managed `EmailService`) under `email_service_dependency_key`, all 13 symbols in `config.signature_namespace` (including `FileConfig`, `GmailConfig`, `TemplateRenderer`), and `config` under `email_service_state_key` in `app.state`.
- Inside request DI or `async with config.provide_service() as mailer:` (an `AsyncServiceProvider`), the backend opens lazily on the first non-empty send, stays open for reuse across sends in that scope, and closes on exit (even if a handler raises).
- `EmailConfig(enabled=False)` short-circuits `send_messages()` to return `0` without opening any backend connection.
- Outside HTTP DI, enter `async with plugin.get_service(app.state) as mailer:` or `async with config.provide_service() as mailer:`. An unentered `EmailService` opens and closes a fresh backend per send call.

```python
from litestar import Litestar, Request, get
from litestar.events import listener
from litestar.params import FromPath
from litestar_email import EmailConfig, EmailMessage, EmailPlugin

email_config = EmailConfig(backend="memory", from_email="noreply@example.com")


@get("/register/{email:str}")
async def register(email: FromPath[str], request: Request) -> dict[str, str]:
    """Emit a background registration event outside request-scoped DI."""
    request.app.emit("user.registered", email)
    return {"status": "queued"}


@listener("user.registered")
async def on_user_registered(email: str) -> None:
    """Open a managed EmailService inside an event listener."""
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

## Exception Hierarchy & Optional Dependency Helpers

```text
EmailError
├── EmailBackendError
├── EmailDeliveryError
│   ├── EmailConnectionError
│   ├── EmailAuthenticationError
│   └── EmailRateLimitError
└── MissingDependencyError (also inherits ImportError)
```

- HTTP API backends map `429` to `EmailRateLimitError` (with RFC 9110 `Retry-After` parsed from integer/float seconds or HTTP-date), `401`/`403` to `EmailAuthenticationError`, and other `>=400` responses directly to `EmailDeliveryError("<Provider> API error: <status> - <detail>")`.
- `MissingDependencyError` prints both `pip install litestar-email[<extra>]` and `pip install <package>` commands.
- Unknown backend/transport names and invalid `FileConfig.format` raise `ValueError`.
- `litestar_email.typing` exposes `*_INSTALLED` lazy flags (`HTTPX2_INSTALLED`, `AIOHTTP_INSTALLED`, `AIOSMTPLIB_INSTALLED`, `BOTOCORE_INSTALLED`, `GOOGLE_AUTH_INSTALLED`, `DISHKA_INSTALLED`, `LITESTAR_QUEUES_INSTALLED`, `LITESTAR_SECURITY_INSTALLED`) and `ensure_*` helpers (also exported from `litestar_email.utils`, including `ensure_botocore`, `ensure_google_auth`, `ensure_httpx2`).

Catch specific delivery failures before `EmailDeliveryError`, logging only `type(exc).__name__`:

```python
from litestar_email import (
    EmailAuthenticationError,
    EmailConnectionError,
    EmailDeliveryError,
    EmailRateLimitError,
)

try:
    await mailer.send_message(message)
except EmailRateLimitError as exc:
    await schedule_retry(delay=exc.retry_after or 60)
except EmailAuthenticationError:
    await alert_operators("Email credentials were rejected")
except EmailConnectionError:
    await schedule_retry(delay=30)
except EmailDeliveryError:
    await record_delivery_failure()
```

## Testing

`InMemoryBackend.outbox` is a class-level list shared across instances. Clear it around each test:

```python
from collections.abc import Iterator

import pytest
from litestar_email import EmailConfig, EmailMessage
from litestar_email.backends import InMemoryBackend


@pytest.fixture(autouse=True)
def clear_email_outbox() -> Iterator[None]:
    """Reset the shared in-memory outbox around each test."""
    InMemoryBackend.clear()
    yield
    InMemoryBackend.clear()


@pytest.mark.anyio
async def test_welcome_email() -> None:
    """Verify delivery through InMemoryBackend.outbox."""
    config = EmailConfig(backend="memory", from_email="test@example.com")

    async with config.provide_service() as mailer:
        sent = await mailer.send_message(
            EmailMessage(
                subject="Welcome",
                body="Thanks for signing up.",
                to=["user@example.com"],
            ),
        )

    assert sent == 1
    assert len(InMemoryBackend.outbox) == 1
    assert InMemoryBackend.outbox[0].subject == "Welcome"
```

To test HTTP API backends offline without mocking internal client methods, pass a custom `HTTPTransport` subclass backed by `Httpx2Transport(transport=httpx2.MockTransport(...))`:

```python
import httpx2
from litestar_email import ResendBackend, ResendConfig
from litestar_email.transports import Httpx2Transport


def handler(request: httpx2.Request) -> httpx2.Response:
    """Return a synthetic Resend API response."""
    return httpx2.Response(200, json={"id": "msg_123"})


class MockResendTransport(Httpx2Transport):
    """Httpx2Transport bound to httpx2.MockTransport for unit tests."""

    def __init__(self) -> None:
        super().__init__(transport=httpx2.MockTransport(handler))


backend = ResendBackend(ResendConfig(api_key="re_test", http_transport=MockResendTransport))
```

Use `EmailConfig(backend=FileConfig(path=tmp_path))` when tests need to inspect rendered RFC 5322 `.eml` or `.txt` files on disk.
