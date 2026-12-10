---
name: litestar-email
description: "Use when working with litestar_email, EmailPlugin, EmailConfig, EmailService, EmailMessage, EmailMultiAlternatives, InMemoryBackend, FileConfig, SMTPConfig, GmailConfig, ResendConfig, SendGridConfig, MailgunConfig, SESConfig, TemplateRenderer. Not for marketing APIs — use vendor SDKs."
---

# litestar-email

`litestar-email` 0.5.1 provides one async sending interface for console, memory, file, SMTP, Gmail, Resend, SendGrid, Mailgun, Amazon SES, and custom backends (Python `>=3.11`, Litestar `>=2.24.0`). Match the backend already selected by the project; keep message construction independent from the transport.

## Code Style Rules

- Inject `NamedDependency[EmailService]` directly from `EmailPlugin` (no manual `Provide(...)` override needed); use `EmailProvider` from `litestar_email.extensions.dishka` for Dishka.
- Annotate route parameters explicitly (`FromPath`, `JSONBody`, `NamedDependency[EmailService]`) for warning-free Litestar `>=2.24.0` handlers.
- Pass `to`, `cc`, `bcc`, and `reply_to` as `list[str]`.
- Pass attachment content as `bytes`; perform any file I/O asynchronously before building the message.
- Await `send_message()` and `send_messages()`; keep SMTP passwords, OAuth tokens, and API keys in the settings layer.

## Quick Reference

### Install & Plugin Configuration

```bash
pip install "litestar-email>=0.5.1"
pip install "litestar-email[httpx2]>=0.5.1"     # default HTTP transport (not bundled by Litestar)
pip install "litestar-email[aiohttp]>=0.5.1"    # alternative HTTP transport
pip install "litestar-email[smtp]>=0.5.1"       # aiosmtplib (STARTTLS, SSL, XOAUTH2)
pip install "litestar-email[ses,httpx2]>=0.5.1" # botocore SigV4 + HTTP transport
pip install "litestar-email[google,httpx2]>=0.5.1" # google-auth ADC + Workspace delegation
pip install "litestar-email[dishka]>=0.5.1"     # EmailProvider extension
pip install "litestar-email[queues]>=0.5.1"     # litestar-queues task helpers
pip install "litestar-email[security]>=0.5.1"   # litestar-security dispatcher
```

```python
from os import environ

from litestar import Litestar
from litestar_email import EmailConfig, EmailPlugin, SMTPConfig

email_config = EmailConfig(
    backend=SMTPConfig(
        host="smtp.example.com",
        port=587,
        username=environ["SMTP_USERNAME"],
        password=environ["SMTP_PASSWORD"],
        use_tls=True,
    ),
    from_email="noreply@example.com",
    from_name="Example App",
)

app = Litestar(plugins=[EmailPlugin(config=email_config)])
```

| `EmailConfig` Field | Default | Contract |
| --- | --- | --- |
| `backend` | `"console"` | Registered name, import path, or built-in backend config object |
| `from_email` / `from_name` | `"noreply@localhost"` / `""` | Default sender address and display name |
| `fail_silently` | `False` | Backend-specific best-effort delivery flag (never suppresses HTTP 401/403/429) |
| `enabled` | `True` | When `False`, sends return `0` without opening backend connections |
| `email_service_dependency_key` | `"mailer"` | Litestar DI key registered by `EmailPlugin` |
| `email_service_state_key` | `"mailer"` | App state key holding the `EmailConfig` instance |

### Injecting and Reusing `EmailService`

`EmailPlugin` subclasses `litestar.plugins.InitPlugin` and registers an async-generator dependency (`EmailConfig.dependencies`) under `email_service_dependency_key` (`"mailer"`). Handlers receive a managed `EmailService` directly:

- Backend connections open lazily on the first non-empty send, stay open for reuse across sends in that request or `async with` block, and close on exit even when a handler raises.
- Override `email_service_dependency_key` on `EmailConfig` (e.g., `email_service_dependency_key="raw_mailer"`) if registering a separate custom `"mailer"` provider alongside `EmailPlugin`.
- With Dishka, register `EmailProvider(config, renderer=...)` from `litestar_email.extensions.dishka` (`EmailConfig` and optional `TemplateRenderer` at `Scope.APP`, `EmailService` at `Scope.REQUEST`).
- Outside HTTP DI (background workers, event listeners, scripts), use `async with config.provide_service() as mailer:` (or `async with plugin.get_service(app.state) as mailer:`).

```python
from litestar import get
from litestar.di import NamedDependency
from litestar.params import FromPath
from litestar_email import EmailMessage, EmailService


@get("/welcome/{email:str}")
async def send_welcome(
    email: FromPath[str],
    mailer: NamedDependency[EmailService],
) -> dict[str, int]:
    """Send a welcome email using EmailPlugin's built-in async-generator DI."""
    sent = await mailer.send_message(
        EmailMessage(subject="Welcome", body="Hello!", to=[email]),
    )
    return {"sent": sent}
```

### Constructing Messages, Serialization, Templates, & Extensions

`EmailMessage` requires `subject` and defaults `body` to `""` (`to`, `cc`, `bcc`, `reply_to` are `list[str]`, `attachments` are `list[tuple[str, bytes, str]]`, `alternatives` are `list[tuple[str, str]]`). `recipients()` returns `to + cc + bcc`. `EmailMessage` does not accept `html_body` or `from_name` (put per-message display names in `from_email="Name <addr@example.com>"`, or use `EmailMultiAlternatives(html_body=...)`, which avoids duplicate `text/html` entries).

- **Serialization**: `EmailMessage.to_dict()` and `EmailMessage.from_dict()` produce JSON-safe payloads with base64-encoded attachments (`EmailMultiAlternatives` round-trips `html_body` without duplicating alternatives).
- **Templates**: `TemplateRenderer(template_dir, *, aliases=..., url_keys=..., defaults=..., strict=...)` renders cached `{{PLACEHOLDER}}` HTML files with `html.escape(..., quote=True)`, `http`/`https` URL validation on `url_keys`, `strict=True` `KeyError` (otherwise `{{MISSING:<KEY>}}`), and `render_message(...)` plain-text fallback via `html_to_text()`. Registered in `EmailConfig.signature_namespace`.
- **Extensions** (`litestar_email.extensions`):
  - `dishka` (`[dishka]`): `EmailProvider(config, renderer=None)`
  - `queues` (`[queues]`): `create_send_email_task()` and `enqueue_email()` with exponential retry backoff and `EmailAuthenticationError` mapped to `NonRetryableError`
  - `security` (`[security]`): `SecurityEmailDispatcher` adapting `NotificationCommand` to `TemplateRenderer` + `EmailService` or an async `enqueue` callback
- **Domain wrappers**: Gate delivery behind `enabled`, supply a plain-text fallback, `html.escape(...)` user input, and log only `type(exc).__name__` on delivery failures.

### Backends, Transports, Exceptions, and Testing

| Backend / Use | Config | Extra |
| --- | --- | --- |
| Console / Tests | `backend="console"` or `backend="memory"` (`InMemoryBackend.outbox`) | None |
| Local files (`.eml` / `.txt`) | `FileConfig(path="./emails", format="eml")` | None |
| SMTP / Workspace Relay / `XOAUTH2` | `SMTPConfig(host=..., port=..., local_hostname=..., oauth2_token_provider=...)` | `smtp` |
| Gmail REST API v1 (send or drafts) | `GmailConfig(access_token=..., token_provider=..., create_draft=...)` | `httpx2` or `aiohttp` (+ `google` for ADC) |
| Resend / SendGrid / Mailgun | `ResendConfig` / `SendGridConfig` / `MailgunConfig` | `httpx2` or `aiohttp` |
| Amazon SES (`Simple` & `Raw` MIME) | `SESConfig(region=..., endpoint_url=...)` | `ses` + `httpx2` or `aiohttp` |
| Custom | Subclass `BaseEmailBackend` or `@email_backend(...)` | Project-specific |

HTTP API backends default to `http_transport="httpx2"` (also accepts `"aiohttp"` or a custom `HTTPTransport`). Use `Httpx2Transport(transport=httpx2.MockTransport(...))` to test HTTP backends, `FileConfig(path=tmp_path)` to inspect `.eml`/`.txt` output, and `backend="memory"` with `InMemoryBackend.clear()` for unit tests. Catch `EmailRateLimitError`, `EmailAuthenticationError`, and `EmailConnectionError` before `EmailDeliveryError`. See [Backends, SES, Gmail, Templates, Extensions, and Testing](references/backends-and-testing.md) for all config defaults, `SES` `Raw` MIME behavior, `AsyncServiceProvider`, and fixtures.

<workflow>

## Workflow

1. **Match the project's backend and extras**: Inspect installed extras (`httpx2`, `aiohttp`, `smtp`, `ses`, `google`, `dishka`, `queues`, `security`); keep the active backend unless asked to migrate.
2. **Configure `EmailConfig` & `EmailPlugin`**: Set `backend`, sender defaults, `enabled`, and override `email_service_dependency_key` if registering a custom `"mailer"` provider.
3. **Wire DI or context reuse**: Inject `NamedDependency[EmailService]` directly in handlers (or `EmailProvider` with Dishka); use `async with config.provide_service() as mailer:` (or `plugin.get_service(app.state)`) in workers and event listeners.
4. **Build messages and queue safely**: Use `EmailMessage`, `EmailMultiAlternatives`, or `TemplateRenderer`; serialize with `to_dict()` / `from_dict()` when queueing through `create_send_email_task()` and `enqueue_email()`.
5. **Handle failures & test**: Catch specific `EmailDeliveryError` subclasses (logging `type(exc).__name__` only), and verify deliveries with `InMemoryBackend.outbox`, `FileConfig(path=tmp_path)`, or `Httpx2Transport(transport=httpx2.MockTransport(...))`.

</workflow>

<guardrails>

## Guardrails

- **Do not pass `html_body` to `EmailMessage`** — use `attach_alternative(..., "text/html")`, `EmailMultiAlternatives`, or `TemplateRenderer`.
- **Do not import nonexistent or removed symbols** (`ConsoleConfig`, `InMemoryConfig`, `EmailAttachment`, `FallbackConfig`, `RateLimitConfig`, `RetryConfig`, or legacy `httpx` transport symbols/extra) — use `backend="console"` / `"memory"`, `(filename, content_bytes, mimetype)` tuples, and `httpx2` (`Httpx2Transport`, `Httpx2Response`, `ensure_httpx2()`).
- **Do not pass `http_transport="httpx"`** — it raises `ValueError`; install `litestar-email[httpx2]` (Litestar 2.x bundles legacy `httpx`, not `httpx2`) or `litestar-email[aiohttp]`.
- **Pass `reply_to` as `list[str]` and attachments as `bytes`**, never bare paths or strings.
- **Avoid `EmailPlugin` DI key collisions** — override `email_service_dependency_key` when registering a custom `"mailer"` provider.
- **Reuse connections in worker and event-listener code** — enter `async with config.provide_service() as mailer:` or `async with plugin.get_service(app.state) as mailer:`.
- **Do not send empty SES messages** — `SESBackend` requires text `body` or a `text/html` alternative; attachments and custom headers switch automatically to `Content.Raw` MIME (`include_bcc=False`, `Reply-To` in MIME headers).
- **Never rely on `fail_silently=True` for HTTP auth or rate limits** — `401`/`403` (`EmailAuthenticationError`) and `429` (`EmailRateLimitError`) always propagate across Resend, SendGrid, Mailgun, SES, and Gmail (whereas `SMTPBackend.open()` suppresses `EmailAuthenticationError` when `fail_silently=True`).
- **Mock `aiohttp` `session.post` as an async context manager** — `aiohttp` availability is checked at backend `__init__`, and response bodies are read inside `async with session.post(...)`.
- **Never log credentials, OAuth tokens, API keys, or message payloads** — log only `type(exc).__name__`.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] Python `>=3.11`, Litestar `>=2.24.0`, `litestar-email>=0.5.1`, and selected extras (`httpx2`/`aiohttp`, `smtp`, `ses`, `google`, `dishka`, `queues`, `security`) are installed
- [ ] `EmailPlugin(config=...)` registered; `email_service_dependency_key` overridden if a custom `"mailer"` DI provider exists
- [ ] Handlers use explicit markers (`FromPath`, `JSONBody`, `NamedDependency[EmailService]`) or Dishka `EmailProvider`
- [ ] Workers and event listeners enter `async with config.provide_service() as mailer:` or `async with plugin.get_service(app.state) as mailer:`
- [ ] Messages use `TemplateRenderer` or `html.escape` with plain-text fallback; queued payloads use `to_dict()` / `from_dict()`
- [ ] HTTP backends use `httpx2` or `aiohttp`; SES messages include text or HTML; tests clear and assert `InMemoryBackend.outbox`

</validation>

<example>

## Example

**Task:** Configure `EmailPlugin` with `enabled=True`, accept a validated `msgspec.Struct` payload, escape user HTML, and inject `NamedDependency[EmailService]` directly from the plugin without manual `Provide(...)` overrides.

```python
from html import escape

import msgspec
from litestar import Litestar, post
from litestar.di import NamedDependency
from litestar.params import JSONBody
from litestar_email import EmailConfig, EmailMessage, EmailPlugin, EmailService

email_config = EmailConfig(
    backend="memory",
    from_email="notifications@example.com",
    from_name="Example App",
    enabled=True,
)


class Notification(msgspec.Struct):
    """Notification request payload."""

    recipient: str
    subject: str
    text: str


@post("/notifications")
async def create_notification(
    data: JSONBody[Notification],
    mailer: NamedDependency[EmailService],
) -> dict[str, int]:
    """Send plain-text and escaped HTML email via request-scoped EmailService."""
    message = EmailMessage(subject=data.subject, body=data.text, to=[data.recipient])
    message.attach_alternative(content=f"<p>{escape(data.text)}</p>", mimetype="text/html")
    return {"sent": await mailer.send_message(message)}


app = Litestar(
    route_handlers=[create_notification],
    plugins=[EmailPlugin(config=email_config)],
)
```

</example>

## References Index

- **[Backends, SES, Gmail, Templates, Extensions, and Testing](references/backends-and-testing.md)** — all backend configs, `SMTP` `XOAUTH2`, `FileBackend`, `GmailBackend`, `SES` `Raw` MIME, `TemplateRenderer`, `to_dict()` / `from_dict()`, extensions (`dishka`, `queues`, `security`), transports, exceptions, and testing fixtures.
- **[Litestar DI & Dishka](../litestar/references/di-and-dishka.md)** — Litestar `Provide` and Dishka patterns.
- **[Litestar Queues](../litestar-queues/SKILL.md)** / **[Litestar SAQ](../litestar-saq/SKILL.md)** — background delivery queues.
- **[Litestar Testing](../litestar-testing/SKILL.md)** — application test patterns.

## Official References

- [PyPI release 0.5.1](https://pypi.org/project/litestar-email/0.5.1/)
- [Documentation](https://litestar-org.github.io/litestar-email/)
- [Changelog](https://litestar-org.github.io/litestar-email/changelog.html)
- [Message API](https://github.com/litestar-org/litestar-email/blob/main/src/litestar_email/message.py)
- [Configuration API](https://github.com/litestar-org/litestar-email/blob/main/src/litestar_email/config.py)
- [Plugin integration](https://github.com/litestar-org/litestar-email/blob/main/src/litestar_email/plugin.py)
- [SES backend](https://github.com/litestar-org/litestar-email/blob/main/src/litestar_email/backends/ses.py)

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
