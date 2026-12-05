---
name: litestar-email
description: "Use when working with litestar_email, EmailPlugin, EmailConfig, EmailService, EmailMessage, EmailMultiAlternatives, InMemoryBackend, SMTPConfig, ResendConfig, SendGridConfig, MailgunConfig, SESConfig. Not for marketing APIs — use vendor SDKs."
---

# litestar-email

`litestar-email` 0.4.0 provides one async sending interface for console, memory, SMTP, Resend, SendGrid, Mailgun, Amazon SES, and custom backends. Match the backend already selected by the project; keep message construction independent from the transport.

## Code Style Rules

- Use `NamedDependency[EmailService]` with `Provide(email_config.provide_service().__aiter__)` (or `FromDishka[EmailService]` with Dishka) for request-scoped `EmailService` injection.
- Pass `to`, `cc`, `bcc`, and `reply_to` as `list[str]`.
- Pass attachment content as `bytes`; perform any file I/O asynchronously before building the message.
- Await `send_message()` and `send_messages()`; keep SMTP passwords and API keys in the settings layer.

## Quick Reference

### Install & Plugin Configuration

```bash
pip install "litestar-email>=0.4.0"
pip install "litestar-email[smtp]>=0.4.0"     # aiosmtplib
pip install "litestar-email[ses]>=0.4.0"      # botocore for SigV4
pip install "litestar-email[httpx]>=0.4.0"    # default HTTP transport
pip install "litestar-email[aiohttp]>=0.4.0"  # alternative HTTP transport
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
| `fail_silently` | `False` | Backend-specific best-effort delivery flag |
| `email_service_dependency_key` | `"mailer"` | Litestar DI key registered by `EmailPlugin` |
| `email_service_state_key` | `"mailer"` | App state key holding the `EmailConfig` instance |

### Injecting and Reusing `EmailService`

`EmailPlugin` registers `Provide(config.provide_service, sync_to_thread=False)` under `email_service_dependency_key` (`"mailer"`), which yields an `AsyncServiceProvider`. For handlers expecting an open `EmailService`:

- Override `Provide(email_config.provide_service().__aiter__)` on the route/router/app, or override `email_service_dependency_key` on `EmailConfig` (e.g., `email_service_dependency_key="email_service"`) when registering your own custom `"mailer"` DI provider alongside `EmailPlugin`.
- With Dishka, yield `EmailService` from a `Scope.REQUEST` provider (`async with config.provide_service() as mailer: yield mailer`) and inject `FromDishka[EmailService]`.
- Outside HTTP DI (background workers or scripts), reuse one backend connection across sends with `async with plugin.get_service(app.state) as mailer:` (an unentered `plugin.get_service(app.state)` creates, opens, and closes a fresh backend per send).

```python
from collections.abc import AsyncIterator

from dishka import Provider, Scope
from dishka.integrations.litestar import FromDishka, inject
from litestar import post
from litestar_email import EmailConfig, EmailMessage, EmailService


def build_email_provider(config: EmailConfig) -> Provider:
    async def provide_mailer() -> AsyncIterator[EmailService]:
        async with config.provide_service() as mailer:
            yield mailer

    provider = Provider(scope=Scope.REQUEST)
    provider.provide(provide_mailer)
    return provider


@post("/welcome")
@inject
async def send_welcome(email_service: FromDishka[EmailService]) -> dict[str, int]:
    """Send a welcome email using request-scoped Dishka injection."""
    sent = await email_service.send_message(
        EmailMessage(subject="Welcome", body="Hello!", to=["user@example.com"]),
    )
    return {"sent": sent}
```

### Constructing Messages & Domain Wrapper Best Practices

`EmailMessage` requires `subject` and `body` (`to`, `cc`, `bcc`, `reply_to` are `list[str]`, `attachments` are `list[tuple[str, bytes, str]]`, `alternatives` are `list[tuple[str, str]]`). `recipients()` returns `to + cc + bcc`. `EmailMessage` does not accept `html_body` or `from_name` (put per-message display names in `from_email="Name <addr@example.com>"`, or use `EmailMultiAlternatives(html_body=...)`).

When wrapping `EmailService` in an application service:

- Gate delivery behind an explicit `enabled: bool` flag so non-sending environments stay no-ops.
- Generate an automatic plain-text fallback when callers provide HTML-only content.
- Escape user-controlled values with `html.escape(...)` before formatting HTML fragments.
- Log only `type(exc).__name__` on delivery failures—never log message bodies, recipient PII, or SMTP/API credentials.

### Backends, Exceptions, and In-Memory Testing

| Backend / Use | Config | Extra |
| --- | --- | --- |
| Console / Tests | `backend="console"` or `backend="memory"` (`InMemoryBackend.outbox`) | None |
| SMTP | `backend=SMTPConfig(host=..., port=..., use_tls=...)` | `smtp` |
| Resend / SendGrid / Mailgun | `ResendConfig` / `SendGridConfig` / `MailgunConfig` | `httpx` or `aiohttp` |
| Amazon SES (`SendEmail` Simple) | `SESConfig(...)` (rejects attachments with `EmailDeliveryError`) | `ses` + `httpx` or `aiohttp` |
| Custom | Subclass `BaseEmailBackend` or `@email_backend(...)` | Project-specific |

Catch `EmailRateLimitError`, `EmailAuthenticationError`, and `EmailConnectionError` before `EmailDeliveryError`. Clear `InMemoryBackend.outbox` around tests. See [Backends, SES, Lifecycle, Exceptions, and Testing](references/backends-and-testing.md) for `AsyncServiceProvider` details, backend defaults, SigV4 rules, and pytest fixtures.

<workflow>

## Workflow

1. **Match the project's backend**: Inspect existing providers and extras (`smtp`, `ses`, `httpx`, `aiohttp`); keep the active backend unless asked to migrate.
2. **Configure `EmailConfig` & `EmailPlugin`**: Set `backend`, default sender, and override `email_service_dependency_key` if registering a separate custom `"mailer"` provider.
3. **Wire DI or context reuse**: Bind `Provide(email_config.provide_service().__aiter__)` or Dishka `Scope.REQUEST` in handlers; use `async with plugin.get_service(app.state) as mailer:` in workers/batches.
4. **Build messages safely**: Construct `EmailMessage` (with plain-text fallback) or `EmailMultiAlternatives`, `html.escape` interpolated fields, and pass attachment `(filename, content_bytes, mimetype)` tuples.
5. **Handle failures & test**: Catch specific `EmailDeliveryError` subclasses (logging `type(exc).__name__` only), and verify deliveries with `backend="memory"` + `InMemoryBackend.outbox`.

</workflow>

<guardrails>

## Guardrails

- **Do not pass `html_body` to `EmailMessage`** — use `attach_alternative(..., "text/html")` or `EmailMultiAlternatives`.
- **Do not import nonexistent symbols** (`ConsoleConfig`, `InMemoryConfig`, `EmailAttachment`, `FallbackConfig`, `RateLimitConfig`, `RetryConfig`) — use `backend="console"` / `"memory"` and `(filename, content_bytes, mimetype)` tuples.
- **Pass `reply_to` as `list[str]` and attachments as `bytes`**, never bare paths or strings.
- **Avoid raw `EmailPlugin` DI key collisions** — bind `Provide(email_config.provide_service().__aiter__)` for `NamedDependency[EmailService]`, or override `email_service_dependency_key` when registering a custom `"mailer"` provider.
- **Reuse connections in batch/worker code** — enter `async with plugin.get_service(app.state) as mailer:` instead of calling `mailer.send_message(...)` on an unentered service.
- **Do not send attachments on SES** — SES `0.4.0` uses `Simple` content and raises `EmailDeliveryError`; use SMTP or another attachment-capable backend.
- **Never rely on `fail_silently=True` for rate limits or SES auth** — `EmailRateLimitError` (HTTP backends) and `EmailAuthenticationError` (SES) always propagate.
- **Never log credentials, API keys, or message payloads** — log only `type(exc).__name__`.

</guardrails>

<validation>

## Validation Checkpoint

- [ ] `litestar-email>=0.4.0` and the selected backend extra (`smtp`, `ses`, `httpx`, `aiohttp`) are installed
- [ ] `EmailPlugin(config=...)` registered; `email_service_dependency_key` overridden if a custom `"mailer"` DI provider exists
- [ ] Handlers bind `Provide(email_config.provide_service().__aiter__)` (`NamedDependency[EmailService]`) or Dishka `FromDishka[EmailService]`
- [ ] Batch/worker senders enter `async with plugin.get_service(app.state) as mailer:` to reuse one open backend
- [ ] Domain wrappers gate sends with an `enabled` flag, provide plain-text fallback, `html.escape` user inputs, and log exception types only
- [ ] SES messages contain no attachments and include text or HTML; tests clear and assert `InMemoryBackend.outbox`

</validation>

<example>

## Example

**Task:** Define a validated `msgspec.Struct` request DTO, escape user HTML, override `email_service_dependency_key` alongside a custom wrapper, and reuse a managed `EmailService`.

```python
from html import escape

import msgspec
from litestar import Litestar, post
from litestar.di import NamedDependency, Provide
from litestar.params import JSONBody
from litestar_email import EmailConfig, EmailMessage, EmailPlugin, EmailService

email_config = EmailConfig(
    backend="memory",
    from_email="notifications@example.com",
    from_name="Example App",
    email_service_dependency_key="raw_mailer",
)


class Notification(msgspec.Struct):
    """Notification request payload."""

    recipient: str
    subject: str
    text: str


async def provide_mailer() -> EmailService:
    """Provide an EmailService instance (or enter async context per request)."""
    return email_config.get_service()


@post(
    "/notifications",
    dependencies={"mailer": Provide(email_config.provide_service().__aiter__)},
)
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

- **[Backends, SES, Lifecycle, Exceptions, and Testing](references/backends-and-testing.md)** — `AsyncServiceProvider` raw usage, SMTP / Resend / SendGrid / Mailgun / SES configs, custom backends, SigV4 rules, exception hierarchy, and `InMemoryBackend.outbox` fixtures.
- **[Litestar DI & Dishka](../litestar/references/di-and-dishka.md)** — Litestar `Provide` and Dishka patterns.
- **[Litestar Queues](../litestar-queues/SKILL.md)** / **[Litestar SAQ](../litestar-saq/SKILL.md)** — background delivery queues.
- **[Litestar Testing](../litestar-testing/SKILL.md)** — application test patterns.

## Official References

- [PyPI release 0.4.0](https://pypi.org/project/litestar-email/0.4.0/)
- [Message API at v0.4.0](https://github.com/litestar-org/litestar-email/blob/v0.4.0/src/litestar_email/message.py)
- [Configuration API at v0.4.0](https://github.com/litestar-org/litestar-email/blob/v0.4.0/src/litestar_email/config.py)
- [Service lifecycle at v0.4.0](https://github.com/litestar-org/litestar-email/blob/v0.4.0/src/litestar_email/service.py)
- [SES backend at v0.4.0](https://github.com/litestar-org/litestar-email/blob/v0.4.0/src/litestar_email/backends/ses.py)

## Shared Styleguide Baseline

- [General Principles](../litestar-styleguide/references/general.md)
- [Python](../litestar-styleguide/references/python.md)
- [Litestar](../litestar-styleguide/references/litestar.md)
