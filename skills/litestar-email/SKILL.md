---
name: litestar-email
description: "Send async email in Litestar via EmailPlugin, backends, templates, and InMemoryBackend. Use when wiring SMTP, Gmail, Resend, SendGrid, Mailgun, or SES email. Don't use for marketing campaign SDKs."
license: MIT
user-invocable: false
disable-slash-command: true
---

# litestar-email

`litestar-email` provides one async interface for console, memory, file, SMTP, Gmail, Resend, SendGrid, Mailgun, Amazon SES, and custom email backends (Python `>=3.11`, Litestar `>=2.24.0`).

## Rules

- Match the backend already selected by the project unless asked to migrate.
- Inject `NamedDependency[EmailService]` directly from `EmailPlugin` (no manual `Provide(...)`); use `EmailProvider` from `litestar_email.extensions.dishka` with Dishka. Override `email_service_dependency_key` if a separate custom `"mailer"` provider already exists.
- Annotate handler parameters explicitly (`FromPath`, `JSONBody`, `NamedDependency[EmailService]`) for warning-free Litestar `>=2.24.0` handlers.
- Outside HTTP DI (workers, event listeners, scripts), enter `async with config.provide_service() as mailer:` (or `plugin.get_service(app.state)`) so connections open lazily on the first non-empty send, stay open across sends, and close on exit.
- Pass `to`, `cc`, `bcc`, and `reply_to` as `list[str]`, and attachments as `(filename, bytes, mimetype)` tuples (read files asynchronously first).
- Use `EmailMultiAlternatives(html_body=...)`, `attach_alternative(..., "text/html")`, or `TemplateRenderer` for HTML emails; `EmailMessage` does not accept `html_body` or `from_name` (use `from_email="Name <addr@example.com>"` for per-message display names).
- Serialize queued messages with `to_dict()` / `from_dict()`; never pass live backend objects into job payloads.
- Install `litestar-email[httpx2]` (Litestar 2.x does not bundle `httpx2`) or `litestar-email[aiohttp]` for HTTP API backends; passing `http_transport="httpx"` raises `ValueError`.
- Never import unshipped configs (`ConsoleConfig`, `InMemoryConfig`, `EmailAttachment`, `FallbackConfig`, `RateLimitConfig`, `RetryConfig`) or legacy `httpx` transport symbols; use `backend="console"` / `"memory"` and `httpx2` (`Httpx2Transport`, `Httpx2Response`, `ensure_httpx2()`).
- Ensure every SES message has a non-empty text `body` or a `text/html` alternative (`SESBackend` rejects empty messages and switches to `Content.Raw` MIME when `attachments` or `headers` are set).
- Do not rely on `fail_silently=True` for HTTP `401`/`403` (`EmailAuthenticationError`) or `429` (`EmailRateLimitError`); they always propagate across Resend, SendGrid, Mailgun, SES, and Gmail. Catch specific `EmailDeliveryError` subclasses first and log only `type(exc).__name__` (never credentials, tokens, or payloads).
- Test with `backend="memory"` (clearing `InMemoryBackend.outbox` around each test), `FileConfig(path=tmp_path)`, or `Httpx2Transport(transport=httpx2.MockTransport(...))` instead of mocking client internals.

## Install & `EmailConfig` Defaults

```bash
pip install "litestar-email>=0.5.1"
pip install "litestar-email[httpx2]>=0.5.1"        # default HTTP transport
pip install "litestar-email[aiohttp]>=0.5.1"       # alternate HTTP transport
pip install "litestar-email[smtp]>=0.5.1"          # aiosmtplib (STARTTLS, SSL, XOAUTH2)
pip install "litestar-email[ses,httpx2]>=0.5.1"    # botocore SigV4 + HTTP
pip install "litestar-email[google,httpx2]>=0.5.1" # google-auth ADC + delegation
pip install "litestar-email[dishka]>=0.5.1"        # EmailProvider
pip install "litestar-email[queues]>=0.5.1"        # queue task helpers
pip install "litestar-email[security]>=0.5.1"      # SecurityEmailDispatcher
```

`EmailConfig` defaults: `backend="console"`, `from_email="noreply@localhost"`, `from_name=""`, `fail_silently=False`, `enabled=True` (`False` returns `0` without opening connections), `email_service_dependency_key="mailer"`, `email_service_state_key="mailer"`.

## Example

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

For Litestar DI and Dishka container setup, see `litestar`. For background delivery workers, see `litestar-queues` or `litestar-saq`.

## References

| File | Read when |
| --- | --- |
| [Backends, templates, extensions, and testing](references/backends-and-testing.md) | Checking backend config fields/defaults, SMTP `XOAUTH2`, `FileBackend`, Gmail drafts/ADC, SES `Content.Raw` MIME, `TemplateRenderer`, `to_dict()`/`from_dict()`, extensions (`dishka`, `queues`, `security`), transports, exception hierarchy, or pytest fixtures |
