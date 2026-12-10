"""Upstream contract verification for litestar-email 0.5.1."""

import dataclasses
import importlib.util
import inspect
import io
import json
import warnings
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from importlib.metadata import version
from pathlib import Path
from typing import Any, cast

import httpx2
import litestar_email
import litestar_email.backends.ses as ses_module
import litestar_email.transports as transports_module
import litestar_email.typing as email_typing
import litestar_email.utils as email_utils
import pytest
from dishka import make_async_container
from dishka.integrations.litestar import FromDishka, inject, setup_dishka
from litestar import Litestar, get, post
from litestar.di import NamedDependency
from litestar.exceptions import LitestarDeprecationWarning
from litestar.params import FromPath
from litestar.plugins import InitPlugin
from litestar.testing import AsyncTestClient
from litestar_email import (
    AsyncServiceProvider,
    BackendConfig,
    BaseEmailBackend,
    ConsoleBackend,
    EmailAuthenticationError,
    EmailBackendError,
    EmailConfig,
    EmailConnectionError,
    EmailDeliveryError,
    EmailError,
    EmailMessage,
    EmailMultiAlternatives,
    EmailPlugin,
    EmailRateLimitError,
    EmailService,
    FileBackend,
    FileConfig,
    GmailBackend,
    GmailConfig,
    InMemoryBackend,
    MailgunBackend,
    MailgunConfig,
    MissingDependencyError,
    ResendBackend,
    ResendConfig,
    SendGridBackend,
    SendGridConfig,
    SESBackend,
    SESConfig,
    SMTPBackend,
    SMTPConfig,
    TemplateRenderer,
    TokenProvider,
    __project__,
    __version__,
    email_backend,
    get_backend,
    get_backend_class,
    html_to_text,
    list_backends,
)
from litestar_email.extensions.dishka import EmailProvider
from litestar_email.extensions.queues import (
    DEFAULT_EMAIL_QUEUE,
    DEFAULT_EMAIL_RETRIES,
    DEFAULT_EMAIL_TASK_NAME,
    create_send_email_task,
    enqueue_email,
)
from litestar_email.extensions.security import SecurityEmailDispatcher
from litestar_email.transports import (
    AiohttpResponse,
    AiohttpTransport,
    HTTPResponse,
    HTTPTransport,
    Httpx2Response,
    Httpx2Transport,
    get_transport,
)
from litestar_security.accounts import NotificationCommand


class _CapturingTransport(Httpx2Transport):
    """Httpx2Transport wrapper capturing outgoing requests via httpx2.MockTransport."""

    requests: list[httpx2.Request] = []
    status_code: int = 200
    response_body: str = "{}"
    response_headers: dict[str, str] = {}

    def __init__(self) -> None:
        self.requests.clear()

        def handler(request: httpx2.Request) -> httpx2.Response:
            self.requests.append(request)
            return httpx2.Response(
                self.status_code,
                text=self.response_body,
                headers=self.response_headers,
            )

        super().__init__(transport=httpx2.MockTransport(handler))


class _FailingStream(io.StringIO):
    """Text stream that raises OSError on write to verify ConsoleBackend.fail_silently."""

    def write(self, s: str) -> int:
        msg = "stream unavailable"
        raise OSError(msg)


class _LifecycleTrackingBackend(BaseEmailBackend):
    """In-memory backend recording open and close calls for lazy lifecycle checks."""

    events: list[str] = []

    async def open(self) -> bool:
        self.events.append("open")
        return True

    async def close(self) -> None:
        self.events.append("close")

    async def send_messages(self, messages: list[EmailMessage]) -> int:
        self.events.append(f"send:{len(messages)}")
        return len(messages)


def _fake_get_backend(config: EmailConfig, fail_silently: bool | None = None) -> BaseEmailBackend:
    return _LifecycleTrackingBackend()


def _fake_sign_request(backend: SESBackend, url: str, body: bytes) -> dict[str, str]:
    return {"Authorization": "AWS4-HMAC-SHA256 test"}


def test_litestar_email_051_version_and_exports() -> None:
    """Verify installed version, metadata, transport exports, and backend instantiation."""
    sample_cred = "test-placeholder"
    assert version("litestar-email") == "0.5.1"
    assert __project__ == "litestar-email"
    assert __version__ == "0.5.1"
    assert set(list_backends()) >= {
        "console",
        "memory",
        "file",
        "gmail",
        "smtp",
        "resend",
        "ses",
        "sendgrid",
        "mailgun",
    }
    assert isinstance(get_backend(FileConfig()), FileBackend)
    assert isinstance(get_backend(GmailConfig(access_token=sample_cred)), GmailBackend)
    assert isinstance(get_backend(ResendConfig(api_key="re_test")), ResendBackend)
    assert isinstance(get_backend(SendGridConfig(api_key="SG.test")), SendGridBackend)
    assert isinstance(
        get_backend(MailgunConfig(api_key="key-test", domain="mg.example.com")),
        MailgunBackend,
    )
    assert isinstance(get_transport("httpx2"), Httpx2Transport)
    assert all(
        symbol is not None
        for symbol in (
            AiohttpResponse,
            AiohttpTransport,
            AsyncServiceProvider,
            BackendConfig,
            BaseEmailBackend,
            HTTPResponse,
            HTTPTransport,
            Httpx2Response,
            Httpx2Transport,
            TemplateRenderer,
            TokenProvider,
            email_backend,
            get_backend,
            get_transport,
            html_to_text,
        )
    )
    assert importlib.util.find_spec("litestar_email.transports.httpx") is None
    assert hasattr(email_utils, "ensure_botocore")
    assert hasattr(email_utils, "ensure_google_auth")
    assert hasattr(email_utils, "ensure_httpx2")
    assert hasattr(email_typing, "HTTPX2_INSTALLED")
    assert hasattr(email_typing, "GOOGLE_AUTH_INSTALLED")


@pytest.mark.parametrize(
    ("name", "expected_cls"),
    [
        ("console", ConsoleBackend),
        ("litestar_email.backends.console.ConsoleBackend", ConsoleBackend),
        ("memory", InMemoryBackend),
        ("file", FileBackend),
        ("gmail", GmailBackend),
        ("smtp", SMTPBackend),
        ("resend", ResendBackend),
        ("sendgrid", SendGridBackend),
        ("mailgun", MailgunBackend),
        ("ses", SESBackend),
    ],
)
def test_litestar_email_051_backend_registry(name: str, expected_cls: type[BaseEmailBackend]) -> None:
    """Verify get_backend_class resolves every built-in backend and dotted path."""
    assert get_backend_class(name) is expected_cls


@pytest.mark.parametrize(
    "symbol_name",
    [
        "ConsoleConfig",
        "EmailAttachment",
        "FallbackConfig",
        "InMemoryConfig",
        "RateLimitConfig",
        "RetryConfig",
    ],
)
def test_litestar_email_051_absent_top_level_symbols(symbol_name: str) -> None:
    """Verify unshipped config symbols are absent from litestar_email."""
    assert not hasattr(litestar_email, symbol_name)


@pytest.mark.parametrize("symbol_name", ["HttpxTransport", "HttpxResponse"])
def test_litestar_email_051_removed_transport_symbols(symbol_name: str) -> None:
    """Verify removed legacy httpx transport classes are absent from transports."""
    assert not hasattr(transports_module, symbol_name)


def test_litestar_email_051_removed_ensure_httpx_helper() -> None:
    """Verify removed ensure_httpx helper is absent from utils and typing."""
    assert not hasattr(email_utils, "ensure_httpx")
    assert not hasattr(email_typing, "ensure_httpx")


def test_litestar_email_051_backend_configs_and_email_config_defaults() -> None:
    """Verify exact fields and defaults of EmailConfig and all backend config dataclasses."""
    email_cfg = EmailConfig()
    assert email_cfg.backend == "console"
    assert email_cfg.from_email == "noreply@localhost"
    assert email_cfg.from_name == ""
    assert email_cfg.fail_silently is False
    assert email_cfg.enabled is True
    assert (email_cfg.email_service_dependency_key, email_cfg.email_service_state_key) == (
        "mailer",
        "mailer",
    )
    assert "mailer" in email_cfg.dependencies
    assert isinstance(email_cfg.provide_service(), AsyncServiceProvider)
    assert inspect.isasyncgenfunction(email_cfg.provide_service().__aiter__)
    assert set(email_cfg.signature_namespace) == {
        "BaseEmailBackend",
        "EmailConfig",
        "EmailMessage",
        "EmailMultiAlternatives",
        "EmailService",
        "FileConfig",
        "GmailConfig",
        "MailgunConfig",
        "ResendConfig",
        "SESConfig",
        "SMTPConfig",
        "SendGridConfig",
        "TemplateRenderer",
    }

    smtp_cfg = SMTPConfig()
    assert (
        smtp_cfg.host,
        smtp_cfg.port,
        smtp_cfg.username,
        smtp_cfg.password,
        smtp_cfg.use_tls,
        smtp_cfg.use_ssl,
        smtp_cfg.timeout,
        smtp_cfg.local_hostname,
        smtp_cfg.validate_certs,
        smtp_cfg.oauth2_token_provider,
    ) == ("localhost", 25, None, None, False, False, 30, None, True, None)

    file_cfg = FileConfig()
    assert (file_cfg.path, file_cfg.format) == ("./emails", "eml")
    with pytest.raises(ValueError, match="Unsupported file format"):
        FileConfig(format=cast("Any", "mbox"))

    resend_cfg = ResendConfig()
    assert (resend_cfg.api_key, resend_cfg.timeout, resend_cfg.http_transport) == (
        "",
        30,
        "httpx2",
    )

    sendgrid_cfg = SendGridConfig()
    assert (sendgrid_cfg.api_key, sendgrid_cfg.timeout, sendgrid_cfg.http_transport) == (
        "",
        30,
        "httpx2",
    )

    mailgun_cfg = MailgunConfig()
    assert (
        mailgun_cfg.api_key,
        mailgun_cfg.domain,
        mailgun_cfg.region,
        mailgun_cfg.timeout,
        mailgun_cfg.http_transport,
    ) == ("", "", "us", 30, "httpx2")

    ses_cfg = SESConfig()
    assert {f.name for f in dataclasses.fields(SESConfig)} == {
        "region",
        "aws_access_key_id",
        "aws_secret_access_key",
        "aws_session_token",
        "endpoint_url",
        "timeout",
        "http_transport",
    }
    assert (
        ses_cfg.region,
        ses_cfg.aws_access_key_id,
        ses_cfg.aws_secret_access_key,
        ses_cfg.aws_session_token,
        ses_cfg.endpoint_url,
        ses_cfg.timeout,
        ses_cfg.http_transport,
    ) == ("us-east-1", None, None, None, None, 30, "httpx2")

    gmail_cfg = GmailConfig()
    assert (
        gmail_cfg.access_token,
        gmail_cfg.token_provider,
        gmail_cfg.user_id,
        gmail_cfg.api_url,
        gmail_cfg.scopes,
        gmail_cfg.delegated_user,
        gmail_cfg.create_draft,
        gmail_cfg.timeout,
        gmail_cfg.http_transport,
    ) == (
        None,
        None,
        "me",
        "https://gmail.googleapis.com",
        ("https://www.googleapis.com/auth/gmail.send",),
        None,
        False,
        30,
        "httpx2",
    )


def test_litestar_email_051_message_serialization_and_multi_alternatives() -> None:
    """Verify EmailMessage defaults, round-trip serialization, and duplicate HTML guarding."""
    assert list(inspect.signature(EmailMessage).parameters) == [
        "subject",
        "body",
        "from_email",
        "to",
        "cc",
        "bcc",
        "reply_to",
        "headers",
        "attachments",
        "alternatives",
    ]
    assert "html_body" not in inspect.signature(EmailMessage).parameters
    assert "html_body" in inspect.signature(EmailMultiAlternatives).parameters
    assert EmailMessage(subject="Empty body").body == ""

    msg = EmailMultiAlternatives(
        subject="Report",
        body="Plain text",
        from_email="sender@example.com",
        to=["to@example.com"],
        cc=["cc@example.com"],
        bcc=["bcc@example.com"],
        reply_to=["reply@example.com"],
        headers={"X-Custom": "1"},
        html_body="<p>HTML</p>",
        alternatives=[("<p>HTML</p>", "text/html")],
    )
    msg.attach("report.pdf", b"\x00\x01bytes", "application/pdf")
    assert msg.recipients() == ["to@example.com", "cc@example.com", "bcc@example.com"]
    assert msg.alternatives == [("<p>HTML</p>", "text/html")]
    assert msg.attachments == [("report.pdf", b"\x00\x01bytes", "application/pdf")]

    serialized = json.loads(json.dumps(msg.to_dict()))
    restored = EmailMultiAlternatives.from_dict(serialized)
    assert restored.subject == "Report"
    assert restored.html_body == "<p>HTML</p>"
    assert restored.alternatives == [("<p>HTML</p>", "text/html")]
    assert restored.attachments == [("report.pdf", b"\x00\x01bytes", "application/pdf")]
    assert restored.headers == {"X-Custom": "1"}


@pytest.mark.anyio
async def test_litestar_email_051_plugin_di_dishka_and_lazy_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify InitPlugin subclass, warning-free NamedDependency injection, Dishka EmailProvider, and lazy open."""
    InMemoryBackend.clear()
    config = EmailConfig(
        backend="memory",
        from_email="noreply@example.com",
        from_name="Example",
    )
    plugin = EmailPlugin(config=config)
    assert isinstance(plugin, InitPlugin)

    @get("/send-direct/{email:str}")
    async def send_direct(email: FromPath[str], mailer: NamedDependency[EmailService]) -> dict[str, int]:
        sent = await mailer.send_message(
            EmailMessage(subject="Direct", body="Built-in DI", to=[email]),
        )
        return {"sent": sent}

    @post("/send-dishka")
    @inject
    async def send_dishka(mailer: FromDishka[EmailService]) -> dict[str, int]:
        sent = await mailer.send_message(
            EmailMessage(subject="Dishka", body="Via EmailProvider", to=["dishka@example.com"]),
        )
        return {"sent": sent}

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("always", LitestarDeprecationWarning)
        app = Litestar(route_handlers=[send_direct, send_dishka], plugins=[plugin])
        container = make_async_container(EmailProvider(config))
        setup_dishka(container, app)
        async with AsyncTestClient(app=app, raise_server_exceptions=True) as client:
            resp_direct = await client.get("/send-direct/direct@example.com")
            resp_dishka = await client.post("/send-dishka")
        await container.close()

    assert [w for w in recorded if issubclass(w.category, LitestarDeprecationWarning)] == []
    assert "mailer" in app.dependencies
    assert app.state["mailer"] is config
    assert resp_direct.status_code == 200
    assert resp_direct.json() == {"sent": 1}
    assert resp_dishka.status_code == 201
    assert resp_dishka.json() == {"sent": 1}
    assert [m.subject for m in InMemoryBackend.outbox] == ["Direct", "Dishka"]
    InMemoryBackend.clear()

    disabled_cfg = EmailConfig(backend="memory", enabled=False)
    async with disabled_cfg.provide_service() as disabled_mailer:
        assert await disabled_mailer.send_message(EmailMessage(subject="Skipped", to=["a@example.com"])) == 0
    assert InMemoryBackend.outbox == []

    monkeypatch.setattr(_LifecycleTrackingBackend, "events", [])
    lifecycle_cfg = EmailConfig(backend="memory")
    monkeypatch.setattr(EmailConfig, "get_backend", _fake_get_backend)

    @get("/noop")
    async def noop_handler(mailer: NamedDependency[EmailService]) -> str:
        return type(mailer).__name__

    @get("/fail")
    async def failing_handler(mailer: NamedDependency[EmailService]) -> str:
        await mailer.send_message(EmailMessage(subject="Boom", to=["a@example.com"]))
        msg = "boom"
        raise RuntimeError(msg)

    lifecycle_app = Litestar(
        route_handlers=[noop_handler, failing_handler],
        plugins=[EmailPlugin(config=lifecycle_cfg)],
    )
    async with AsyncTestClient(app=lifecycle_app, raise_server_exceptions=False) as client:
        assert (await client.get("/noop")).status_code == 200
        assert _LifecycleTrackingBackend.events == []
        assert (await client.get("/fail")).status_code == 500
    assert _LifecycleTrackingBackend.events == ["open", "send:1", "close"]


@pytest.mark.anyio
async def test_litestar_email_051_file_backend_and_console_fail_silently(tmp_path: Path) -> None:
    """Verify FileBackend .eml/.txt writes match ConsoleBackend and ConsoleBackend honors fail_silently."""
    msg = EmailMessage(subject="Hello World", body="Body text", to=["dev@example.com"])

    eml_backend = FileBackend(FileConfig(path=tmp_path / "eml", format="eml"), default_from_email="noreply@example.com")
    assert await eml_backend.send_messages([msg]) == 1
    eml_files = list((tmp_path / "eml").glob("*.eml"))
    assert len(eml_files) == 1
    parsed = message_from_bytes(eml_files[0].read_bytes())
    assert parsed["Subject"] == "Hello World"

    txt_backend = FileBackend(
        FileConfig(path=tmp_path / "txt", format="text"), default_from_email="noreply@example.com"
    )
    assert await txt_backend.send_messages([msg]) == 1
    txt_files = list((tmp_path / "txt").glob("*.txt"))
    assert len(txt_files) == 1

    stream = io.StringIO()
    console_backend = ConsoleBackend(stream=stream, default_from_email="noreply@example.com")
    assert await console_backend.send_messages([msg]) == 1
    assert txt_files[0].read_text(encoding="utf-8") == stream.getvalue()

    failing_strict = ConsoleBackend(stream=_FailingStream(), fail_silently=False)
    with pytest.raises(EmailDeliveryError, match="Failed to write email to console stream"):
        await failing_strict.send_messages([msg])
    failing_silent = ConsoleBackend(stream=_FailingStream(), fail_silently=True)
    assert await failing_silent.send_messages([msg]) == 0


def test_litestar_email_051_template_renderer_and_extensions(tmp_path: Path) -> None:
    """Verify TemplateRenderer, html_to_text, queues constants/factory, and SecurityEmailDispatcher."""
    template_path = tmp_path / "verify.html"
    template_path.write_text(
        "<style>.x{}</style><h1>Hi {{NAME}}</h1><a href='{{URL}}'>Go</a><p>{{MISSING_KEY}}</p>",
        encoding="utf-8",
    )
    renderer = TemplateRenderer(
        tmp_path,
        aliases={"local.verify": "verify"},
        url_keys={"URL"},
        defaults={"APP": "Demo"},
        strict=False,
    )
    rendered = renderer.render_message(
        "local.verify",
        to="user@example.com",
        subject="Verify",
        context={"NAME": "<Ada>", "URL": "https://example.com/verify"},
    )
    assert rendered.html_body is not None
    assert "&lt;Ada&gt;" in rendered.html_body
    assert "{{MISSING:MISSING_KEY}}" in rendered.html_body
    assert "Hi <Ada>" in rendered.body
    assert ".x{}" not in rendered.body
    assert html_to_text("<script>bad()</script><p>Hello &amp; welcome</p>") == "Hello & welcome"

    with pytest.raises(ValueError, match="http or https"):
        renderer.render("verify", {"NAME": "Ada", "URL": "javascript:alert(1)"})

    strict_renderer = TemplateRenderer(tmp_path, strict=True)
    with pytest.raises(KeyError, match="MISSING_KEY"):
        strict_renderer.render("verify", {"NAME": "Ada", "URL": "https://example.com"})
    renderer.clear_cache()

    assert (DEFAULT_EMAIL_TASK_NAME, DEFAULT_EMAIL_QUEUE, DEFAULT_EMAIL_RETRIES) == (
        "email.send",
        "emails",
        3,
    )
    task = create_send_email_task(EmailConfig(backend="memory"))
    assert callable(task)
    assert inspect.iscoroutinefunction(enqueue_email)

    dispatcher = SecurityEmailDispatcher(renderer)
    sample_verify_code = "verify-placeholder"
    cmd = NotificationCommand(
        template="local.verify",
        destination="user@example.com",
        token=sample_verify_code,
        expires_at=datetime.now(UTC) + timedelta(minutes=30),
        return_url="https://example.com/callback",
    )
    security_msg = dispatcher.build_message(cmd)
    assert security_msg.subject == "Verify your email address"
    assert security_msg.to == ["user@example.com"]


@pytest.mark.anyio
async def test_litestar_email_051_gmail_and_ses_http_contracts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Gmail draft/send URLs, SES Simple vs Raw MIME, endpoint_url, and fail_silently auth/rate propagation."""
    monkeypatch.setattr(_CapturingTransport, "requests", [])
    monkeypatch.setattr(_CapturingTransport, "status_code", 200)
    monkeypatch.setattr(_CapturingTransport, "response_body", '{"id": "1"}')
    monkeypatch.setattr(_CapturingTransport, "response_headers", {})

    sample_cred = "test-placeholder"
    sample_rejected_cred = "rejected-placeholder"
    gmail_send = GmailBackend(
        GmailConfig(access_token=sample_cred, http_transport=_CapturingTransport),
        default_from_email="sender@example.com",
    )
    assert await gmail_send.send_messages([EmailMessage(subject="Hi", body="Text", to=["u@example.com"])]) == 1
    assert str(_CapturingTransport.requests[0].url) == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"

    gmail_draft = GmailBackend(
        GmailConfig(access_token=sample_cred, create_draft=True, http_transport=_CapturingTransport),
        default_from_email="sender@example.com",
    )
    assert await gmail_draft.send_messages([EmailMessage(subject="Draft", body="Text", to=["u@example.com"])]) == 1
    assert str(_CapturingTransport.requests[0].url) == "https://gmail.googleapis.com/gmail/v1/users/me/drafts"
    assert "message" in json.loads(_CapturingTransport.requests[0].content)

    monkeypatch.setattr(_CapturingTransport, "status_code", 401)
    monkeypatch.setattr(_CapturingTransport, "response_body", "unauthorized")
    gmail_auth_fail = GmailBackend(
        GmailConfig(access_token=sample_rejected_cred, http_transport=_CapturingTransport),
        fail_silently=True,
    )
    with pytest.raises(EmailAuthenticationError, match="Gmail authentication failed"):
        await gmail_auth_fail.send_messages([EmailMessage(subject="Auth", body="Text", to=["u@example.com"])])

    monkeypatch.setattr(ses_module, "ensure_botocore", lambda: None)
    monkeypatch.setattr(SESBackend, "_sign_request", _fake_sign_request)
    monkeypatch.setattr(_CapturingTransport, "status_code", 200)
    monkeypatch.setattr(_CapturingTransport, "response_body", "{}")
    ses_backend = SESBackend(
        SESConfig(endpoint_url="http://localhost:4566/", http_transport=_CapturingTransport),
        default_from_email="sender@example.com",
    )
    async with ses_backend:
        with pytest.raises(EmailDeliveryError, match="requires either a text body or an HTML alternative"):
            await ses_backend.send_messages([EmailMessage(subject="Empty", body="", to=["u@example.com"])])

        await ses_backend.send_messages(
            [
                EmailMessage(
                    subject="Simple",
                    body="Text",
                    to=["u@example.com"],
                    reply_to=["reply@example.com"],
                )
            ]
        )
        simple_payload: dict[str, Any] = json.loads(_CapturingTransport.requests[-1].content)
        assert str(_CapturingTransport.requests[-1].url) == "http://localhost:4566/v2/email/outbound-emails"
        assert "Simple" in simple_payload["Content"]
        assert simple_payload["ReplyToAddresses"] == ["reply@example.com"]

        await ses_backend.send_messages(
            [
                EmailMessage(
                    subject="Raw",
                    body="Text",
                    to=["u@example.com"],
                    bcc=["bcc@example.com"],
                    reply_to=["reply@example.com"],
                    attachments=[("note.txt", b"hello", "text/plain")],
                )
            ]
        )
        raw_payload: dict[str, Any] = json.loads(_CapturingTransport.requests[-1].content)
        assert "Raw" in raw_payload["Content"]
        assert "ReplyToAddresses" not in raw_payload
        assert raw_payload["Destination"]["BccAddresses"] == ["bcc@example.com"]

    monkeypatch.setattr(_CapturingTransport, "status_code", 429)
    monkeypatch.setattr(_CapturingTransport, "response_headers", {"Retry-After": "12"})
    ses_rate_limited = SESBackend(
        SESConfig(http_transport=_CapturingTransport),
        fail_silently=True,
    )
    with pytest.raises(EmailRateLimitError) as exc_info:
        await ses_rate_limited.send_messages([EmailMessage(subject="Limit", body="Text", to=["u@example.com"])])
    assert exc_info.value.retry_after == 12


def test_litestar_email_051_exception_hierarchy_contract() -> None:
    """Verify exception inheritance, MissingDependencyError wording, and factory errors."""
    assert issubclass(EmailBackendError, EmailError)
    assert issubclass(EmailDeliveryError, EmailError)
    assert issubclass(EmailConnectionError, EmailDeliveryError)
    assert issubclass(EmailAuthenticationError, EmailDeliveryError)
    assert issubclass(EmailRateLimitError, EmailDeliveryError)
    assert issubclass(MissingDependencyError, (EmailError, ImportError))

    missing_err = MissingDependencyError("google-auth", install_package="google")
    assert "pip install litestar-email[google]" in str(missing_err)
    assert "pip install google-auth" in str(missing_err)

    rate_err = EmailRateLimitError("Rate limited", retry_after=45)
    assert rate_err.retry_after == 45
    assert EmailRateLimitError("Rate limited").retry_after is None

    with pytest.raises(ValueError, match="Unknown backend"):
        get_backend_class("nonexistent_backend")
    with pytest.raises(ValueError, match="Unknown transport"):
        get_transport("httpx")
    with pytest.raises(ValueError, match="Unknown transport"):
        get_transport("nonexistent_transport")
