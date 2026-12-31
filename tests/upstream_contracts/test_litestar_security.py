"""Upstream contract tests for litestar-security."""

import asyncio
import base64
import dataclasses
import inspect
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, cast, overload

import httpx2
import litestar_security
import msgspec
import pytest
from litestar import Controller, Litestar, Router, get, post
from litestar.config.csrf import CSRFConfig
from litestar.connection import ASGIConnection
from litestar.exceptions import ImproperlyConfiguredException, LitestarWarning
from litestar.middleware import ASGIMiddleware
from litestar.openapi.spec import SecurityScheme
from litestar.testing import TestClient
from litestar.types import ASGIApp, Receive, Scope, Send
from litestar_security import (
    CSRF_REQUIRED_OPT_KEY,
    AppleClientSecretSigner,
    AppleNativeExchange,
    AppleNativeUser,
    AppleOAuthProvider,
    AppleServerNotificationEventType,
    AppleServerNotificationPayload,
    AssuranceRequirement,
    AssuranceTrait,
    Authenticated,
    AuthenticationEvidence,
    AuthenticationMechanism,
    AuthenticationOutcome,
    AuthenticationPolicy,
    AuthorizationSnapshot,
    ContentSecurityPolicy,
    CredentialExtraction,
    CredentialRestrictions,
    CSPMode,
    CurrentUser,
    IdentityResolution,
    InvalidCredentials,
    MFAConfig,
    NoCredentials,
    OAuthFormPostCallback,
    PasskeyConfig,
    PresentedCredential,
    Principal,
    PublicController,
    SecureController,
    SecurityConfig,
    SecurityHeadersConfig,
    SecurityPlugin,
    VerificationUnavailable,
    WebSocketCloseCodes,
    WebSocketConnectAuthorization,
    WebSocketConnectTokenIssuer,
    WebSocketConnectTokenService,
    WebSocketSecurityConfig,
    accounts,
    all_of,
    any_of,
    at_least,
    csp_nonce,
    exclude,
    guards,
    issue_websocket_connect_token,
    mechanism,
    optional,
    providers,
    public,
    required,
    requires_all_of,
    requires_any_of,
    requires_assurance,
    requires_at_least,
    requires_authenticated,
    requires_capability,
    requires_one_of,
    requires_role,
    requires_scope,
    requires_tenant,
    requires_tenant_role,
    testing,
)
from litestar_security._cli import security_group
from litestar_security._internal import CSRF_INTERNAL_EXCLUDE_KEY, SAFE_HTTP_METHODS, FrozenDict
from litestar_security.accounts import (
    AccessTokenRevocationStore,
    LocalAuth,
    LocalAuthConfig,
    LocalBearerIdentityResolver,
    MFARequired,
    operations,
)
from litestar_security.accounts._sessions import request_transport_binding
from litestar_security.authentication import AUTH_POLICY_OPT_KEY, OwnedSessionBackend
from litestar_security.guards import AuthorizationDecision
from litestar_security.providers import (
    GOOGLE_ISSUER,
    GOOGLE_TOKENINFO_ENDPOINT,
    GOOGLE_USERINFO_ENDPOINT,
    APIKeyConfig,
    CachedJWKSProvider,
    GoogleIAPClaims,
    GoogleIAPConfig,
    GoogleIAPRequestAudience,
    GoogleIAPWorkforceIdentity,
    HttpxJWKSFetcher,
    JWKSSource,
    OAuthConfig,
    OpaqueTokenCachePolicy,
    OpaqueTokenClaims,
    OpaqueTokenSlot,
    OpaqueTokenValidationConfig,
    ProtectedResourceConfig,
    apple_jwks_source,
    is_private_relay_email,
    parse_apple_user,
)
from litestar_security.providers.jwt import (
    BearerSlotSelector,
    CompositeBearerConfig,
    JWTValidationConfig,
)
from litestar_security.providers.oauth import (
    APPLE_AUTHORIZATION_ENDPOINT,
    APPLE_DEFAULT_SCOPES,
    APPLE_ISSUER,
    APPLE_JWKS_URI,
    APPLE_PRIVATE_RELAY_DOMAIN,
    APPLE_REVOCATION_ENDPOINT,
    APPLE_TOKEN_ENDPOINT,
    OAUTH_BINDING_COOKIE_NAME,
    OAuthClientAuth,
    OAuthEndpointConfig,
    OAuthLifecycleService,
    OAuthProviderClient,
    OAuthProviderRegistration,
    StepUpOAuthAuthorizer,
    aware_utc,
    oauth_binding_cookie,
    oauth_transaction_associated_data,
)
from litestar_security.providers.oidc import OIDCMetadata
from litestar_security.testing import (
    FakeOAuthHTTPTransport,
    InMemorySecurityBackend,
    assert_api_key_store_conformance,
    assert_oauth_transaction_protector_conformance,
    assert_rate_limiter_conformance,
    assert_secret_protector_conformance,
    assert_security_backend_conformance,
    assert_session_registry_conformance,
    assert_websocket_connect_token_store_conformance,
)

_OPAQUE_PREFIX = "opaque_"
_VALID_OPAQUE_SAMPLE = "opaque_valid"
_JWS_HEADER = base64.urlsafe_b64encode(json.dumps({"alg": "RS256"}).encode("ascii")).decode("ascii").rstrip("=")
_JWS_PAYLOAD = base64.urlsafe_b64encode(json.dumps({"sub": "u1"}).encode("ascii")).decode("ascii").rstrip("=")
_JWS_SIGNATURE = base64.urlsafe_b64encode(b"signature").decode("ascii").rstrip("=")
_JWE_HEADER = (
    base64.urlsafe_b64encode(json.dumps({"alg": "dir", "enc": "A256GCM"}).encode("ascii")).decode("ascii").rstrip("=")
)


@dataclasses.dataclass
class _User:
    """Minimal user model for contract tests."""

    id: str


class _CustomSequence(Sequence[GoogleIAPConfig[_User]]):
    """Non-list Sequence verifying SecurityConfig.iap accepts generic sequences."""

    def __init__(self, items: tuple[GoogleIAPConfig[_User], ...]) -> None:
        self._items = items

    @overload
    def __getitem__(self, index: int) -> GoogleIAPConfig[_User]: ...

    @overload
    def __getitem__(self, index: slice) -> Sequence[GoogleIAPConfig[_User]]: ...

    def __getitem__(self, index: int | slice) -> GoogleIAPConfig[_User] | Sequence[GoogleIAPConfig[_User]]:
        return self._items[index]

    def __len__(self) -> int:
        return len(self._items)


class _StaticHeaderSlot:
    """Credential slot extracting an explicit x-custom-token header."""

    name = "static-header"

    def extract(self, connection: ASGIConnection[Any, Any, Any, Any]) -> CredentialExtraction[str]:
        token = connection.headers.get("x-custom-token")
        return PresentedCredential(value=token) if token is not None else NoCredentials()


class _StaticHeaderVerifier:
    """Credential verifier accepting a single test header value."""

    name = "static-header"
    slot = "static-header"
    participates_by_default = True

    async def authenticate(
        self,
        credential: str,
        connection: ASGIConnection[Any, Any, Any, Any],
    ) -> AuthenticationOutcome[str]:
        del connection
        if credential != "valid":
            return InvalidCredentials()
        return Authenticated(
            claims="user-1",
            evidence=AuthenticationEvidence(
                mechanism=self.name,
                slot=self.slot,
                authenticated_at=datetime.now(UTC),
            ),
        )


class _NonDefaultHeaderVerifier:
    """Credential verifier that does not participate in implicit required policies."""

    name = "nd"
    slot = "static-header"
    participates_by_default = False

    async def authenticate(
        self,
        credential: str,
        connection: ASGIConnection[Any, Any, Any, Any],
    ) -> AuthenticationOutcome[str]:
        del credential, connection
        return InvalidCredentials()


class _CustomIdentityResolver:
    """Identity resolver converting string claims to test users."""

    async def resolve(self, claims: str) -> Principal[_User] | InvalidCredentials | VerificationUnavailable:
        return Principal(id=claims, user=_User(id=claims))


class _APIKeyResolver:
    """Shared identity resolver for API key contract tests."""

    async def resolve(self, claims: Any) -> IdentityResolution[_User]:
        return Principal(id=claims.subject_id, user=_User(id=claims.subject_id))


class _DummyIAPResolver:
    """Identity resolver declining IAP claims during configuration checks."""

    async def resolve(self, claims: GoogleIAPClaims) -> IdentityResolution[_User]:
        del claims
        return NoCredentials()


class _BareSessionProbe(ASGIMiddleware):
    """Bare ASGI middleware verifying OwnedSessionBackend compatibility."""

    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        await next_app(scope, receive, send)


class _FakeOpaqueVerifier:
    """Minimal async opaque verifier recording calls and tracking close state."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.closed = False

    async def verify(
        self,
        token: str,
        *,
        now: datetime,
    ) -> Authenticated[OpaqueTokenClaims] | InvalidCredentials | VerificationUnavailable:
        del now
        self.calls.append(token)
        if token != _VALID_OPAQUE_SAMPLE:
            return InvalidCredentials()
        claims = OpaqueTokenClaims(
            issuer=GOOGLE_ISSUER,
            subject="sub-123",
            audiences=frozenset({"api"}),
            client_id="app-client",
            scopes=frozenset({"openid"}),
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
            email="ada@example.com",
            email_verified=True,
        )
        return Authenticated(
            claims=claims,
            evidence=AuthenticationEvidence(
                mechanism="bearer",
                slot="opaque",
                authenticated_at=datetime.now(UTC),
            ),
        )

    async def aclose(self) -> None:
        self.closed = True


class _OpaqueUserResolver:
    """Identity resolver keying opaque principals on issuer and subject."""

    async def resolve(self, claims: OpaqueTokenClaims) -> IdentityResolution[_User]:
        key = f"{claims.issuer}:{claims.subject}"
        return Principal(id=key, display_name=claims.email if claims.email_verified else key, user=_User(id=key))


def _make_iap_jwks(fetcher: HttpxJWKSFetcher) -> CachedJWKSProvider:
    """Build a CachedJWKSProvider targeting Google IAP keys."""
    return CachedJWKSProvider(
        entries=[
            JWKSSource(
                issuer="https://cloud.google.com/iap",
                jwks_uri="https://www.gstatic.com/iap/verify/public_key-jwk",
                algorithms=frozenset({"ES256"}),
            )
        ],
        fetcher=fetcher,
        fetcher_owned=True,
    )


def _close_fetcher(fetcher: HttpxJWKSFetcher) -> None:
    """Close an HttpxJWKSFetcher created in synchronous contract tests."""
    asyncio.run(fetcher.aclose())


def test_policies_guards_config_and_conformance_exports() -> None:
    """Verify policy helpers, guard predicates, config schemas, Principal members, and CLI registration."""
    assert AssuranceRequirement(methods=frozenset({"totp"}), traits=frozenset({AssuranceTrait.PHISHING_RESISTANT}))
    assert AuthorizationDecision(granted=True).granted is True
    assert AUTH_POLICY_OPT_KEY == "auth"
    assert issubclass(PublicController, SecureController)
    assert {"is_authenticated", "require_user", "id", "display_name", "user"} <= set(dir(Principal))
    assert {"store", "step_up_store", "secret_protector", "require_at_login", "login_challenge_store"} <= {
        f.name for f in dataclasses.fields(MFAConfig)
    }
    assert {
        "slots",
        "mechanisms",
        "exclude",
        "local_auth",
        "local_jwks",
        "oauth",
        "protected_resource",
        "mfa",
        "passkeys",
        "api_key",
        "iap",
        "service_token",
        "headers",
        "websocket",
        "authorization_resolver",
        "jwks_providers",
        "jwks_warmup_failure",
        "wire_rename",
    } <= set(inspect.signature(SecurityConfig).parameters)
    assert {"roles", "scopes", "capabilities", "tenant_roles", "tenant_ids", "resources", "attributes"} <= {
        f.name for f in dataclasses.fields(AuthorizationSnapshot)
    }
    assert {"directives", "mode", "nonce_directives"} <= {f.name for f in dataclasses.fields(ContentSecurityPolicy)}
    assert (CSPMode.ENFORCE.value, CSPMode.REPORT_ONLY.value) == ("enforce", "report-only")
    assert isinstance(SecurityHeadersConfig.hardened(), SecurityHeadersConfig)
    assert callable(csp_nonce)
    assert "routes" in security_group.commands


@pytest.mark.parametrize(
    "symbol",
    [
        public,
        required,
        any_of,
        all_of,
        at_least,
        optional,
        exclude,
        mechanism,
        requires_authenticated,
        requires_role("admin"),
        requires_scope("read:all"),
        requires_capability("reports"),
        requires_tenant(),
        requires_tenant_role(roles={"owner"}),
        requires_assurance(methods={"totp"}, traits={AssuranceTrait.USER_VERIFIED}),
        requires_all_of(requires_role("admin")),
        requires_any_of(requires_role("admin"), requires_scope("read:all")),
        requires_at_least(1, requires_role("admin")),
        requires_one_of(requires_role("admin")),
        assert_api_key_store_conformance,
        assert_oauth_transaction_protector_conformance,
        assert_rate_limiter_conformance,
        assert_secret_protector_conformance,
        assert_security_backend_conformance,
        assert_session_registry_conformance,
        assert_websocket_connect_token_store_conformance,
    ],
)
def test_policy_guard_and_conformance_callables(symbol: object) -> None:
    """Verify policy helpers, built guard predicates, and testing conformance helpers are callable."""
    assert callable(symbol)


@pytest.mark.parametrize(
    "legacy_name",
    ["guard_all_of", "guard_any_of", "guard_at_least", "guard_one_of", "requires_team_role"],
)
def test_retired_guard_names_absent(legacy_name: str) -> None:
    """Verify retired guard names are absent from root and public submodules."""
    assert not hasattr(litestar_security, legacy_name)
    assert not hasattr(guards, legacy_name)
    assert not hasattr(accounts, legacy_name)
    assert not hasattr(providers, legacy_name)
    assert not hasattr(testing, legacy_name)


def test_reserved_dependencies_and_well_known_routes() -> None:
    """Verify reserved dependencies, csp_nonce injection, and ProtectedResourceConfig route/exclusion rules."""

    @get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    excluded_router = Router(path="/internal", route_handlers=[ping], opt={"exclude_from_auth": True})
    app = Litestar(route_handlers=[excluded_router], plugins=[SecurityPlugin(SecurityConfig[_User]())])
    assert set(app.dependencies) == {"principal", "security_context", "current_user", "websocket_connect_tokens"}

    @get("/nonce", auth=public(), sync_to_thread=False)
    def render_nonce(csp_nonce: csp_nonce) -> dict[str, str]:
        return {"nonce": csp_nonce}

    nonce_app = Litestar(
        route_handlers=[render_nonce],
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    headers=SecurityHeadersConfig(
                        csp=ContentSecurityPolicy(
                            directives={"default-src": ["'self'"], "script-src": ["'self'"]},
                            mode=CSPMode.ENFORCE,
                            nonce_directives=("script-src",),
                        )
                    )
                )
            )
        ],
    )
    assert "csp_nonce" in nonce_app.dependencies
    with TestClient(app=nonce_app) as client:
        nonce_response = client.get("/nonce")
        assert nonce_response.status_code == 200
        assert nonce_response.json()["nonce"] in nonce_response.headers["content-security-policy"]

    @get("/openid-configuration")
    async def openid_configuration() -> dict[str, str]:
        return {"issuer": "https://auth.example.com"}

    well_known = Router(path="/.well-known", route_handlers=[openid_configuration], opt={"auth": public()})
    protected = ProtectedResourceConfig(
        resource="https://api.example.com",
        authorization_servers=("https://auth.example.com",),
        scopes_supported=("read:orders",),
        register_route=True,
    )
    well_known_app = Litestar(
        route_handlers=[well_known],
        plugins=[SecurityPlugin(SecurityConfig[_User](protected_resource=protected))],
    )
    registered_paths = {route.path for route in well_known_app.routes}
    assert "/.well-known/oauth-protected-resource" in registered_paths
    assert "/.well-known/openid-configuration" in registered_paths

    with pytest.raises(ImproperlyConfiguredException, match="matches a security exclusion pattern"):
        Litestar(
            route_handlers=[well_known],
            plugins=[SecurityPlugin(SecurityConfig[_User](protected_resource=protected, exclude=[r"^/\.well-known"]))],
        )

    unmatched_app = Litestar(
        route_handlers=[],
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    protected_resource=ProtectedResourceConfig(
                        resource="https://api.example.com",
                        authorization_servers=("https://auth.example.com",),
                        scopes_supported=("read:orders",),
                        register_route=False,
                    ),
                    exclude=[r"^/\.well-known"],
                )
            )
        ],
    )
    with pytest.warns(LitestarWarning, match="match no registered route"), TestClient(app=unmatched_app):
        pass


def test_csrf_controller_rules() -> None:
    """Verify PublicController, SecureController exclude(), and CSRF_REQUIRED_OPT_KEY rules."""
    assert frozenset({"GET", "HEAD", "OPTIONS", "QUERY"}) == SAFE_HTTP_METHODS
    assert CSRF_INTERNAL_EXCLUDE_KEY == "litestar_security_internal_csrf_exclude"
    assert CSRF_REQUIRED_OPT_KEY == "csrf_required"
    assert OAUTH_BINDING_COOKIE_NAME == "__Host-litestar-security-oauth"

    csrf_config = CSRFConfig(secret="a" * 32, safe_methods=cast("Any", {"GET", "HEAD", "OPTIONS", "QUERY"}))

    class _InvalidPublicCSRF(PublicController):
        path = "/invalid-public"

        @post("/submit", opt={"exclude_from_csrf": False})
        async def submit(self) -> dict[str, bool]:
            return {"ok": True}

    with pytest.raises(ImproperlyConfiguredException, match="Native CSRF exclusions must be exactly True"):
        Litestar(
            route_handlers=[_InvalidPublicCSRF],
            csrf_config=csrf_config,
            plugins=[SecurityPlugin(SecurityConfig[_User]())],
        )

    class _ExcludedFormController(SecureController):
        path = "/forms"
        auth: ClassVar[AuthenticationPolicy] = exclude()

        @post("/submit", opt={"exclude_from_csrf": False})
        async def submit(self) -> dict[str, bool]:
            return {"ok": True}

    class _PublicLoginController(PublicController):
        path = "/access"

        @post("/login", opt={CSRF_REQUIRED_OPT_KEY: True})
        async def login(self) -> dict[str, bool]:
            return {"ok": True}

        @get("/status")
        async def status(self) -> dict[str, bool]:
            return {"ok": True}

    app = Litestar(
        route_handlers=[_ExcludedFormController, _PublicLoginController],
        csrf_config=csrf_config,
        plugins=[SecurityPlugin(SecurityConfig[_User]())],
    )
    handlers = {
        (route.path, method): handler
        for route in app.routes
        for method, (handler, _) in getattr(route, "route_handler_map", {}).items()
    }
    assert handlers[("/forms/submit", "POST")].opt.get("exclude_from_csrf") is False
    assert "exclude_from_csrf" not in handlers[("/access/login", "POST")].opt
    assert handlers[("/access/status", "GET")].opt.get("exclude_from_csrf") is True


def test_csrf_cookie_issuance_and_header_exemption() -> None:
    """Verify issue_csrf_cookie validation, csrf_exempt_header_credentials rules, and bare ASGI session probes."""
    with pytest.raises(ImproperlyConfiguredException, match="must be a boolean"):
        public(issue_csrf_cookie=cast("Any", "yes"))

    csrf_config = CSRFConfig(secret="a" * 32, safe_methods=cast("Any", {"GET", "HEAD", "OPTIONS", "QUERY"}))

    @get("/csrf", auth=public(issue_csrf_cookie=True))
    async def bootstrap_csrf() -> dict[str, bool]:
        return {"ok": True}

    @post("/bad-csrf", auth=public(issue_csrf_cookie=True))
    async def bad_csrf() -> dict[str, bool]:
        return {"ok": True}

    @post("/mutate", auth=required("static-header"))
    async def mutate() -> dict[str, bool]:
        return {"ok": True}

    with pytest.raises(ImproperlyConfiguredException, match="Public CSRF cookie issuance"):
        Litestar(
            route_handlers=[bad_csrf],
            csrf_config=csrf_config,
            plugins=[SecurityPlugin(SecurityConfig[_User]())],
        )
    with pytest.raises(ImproperlyConfiguredException, match="requires native Litestar CSRF"):
        Litestar(
            route_handlers=[bootstrap_csrf],
            plugins=[SecurityPlugin(SecurityConfig[_User](csrf_exempt_header_credentials=True))],
        )

    header_mechanism = AuthenticationMechanism(
        authenticator=_StaticHeaderVerifier(),
        resolver=_CustomIdentityResolver(),
        scheme_name="CustomHeader",
        security_scheme=SecurityScheme(type="apiKey", name="X-Custom-Token", security_scheme_in="header"),
        header_credential=True,
    )
    hybrid_app = Litestar(
        route_handlers=[bootstrap_csrf, mutate],
        csrf_config=csrf_config,
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    slots=(_StaticHeaderSlot(),),
                    mechanisms=(header_mechanism,),
                    csrf_exempt_header_credentials=True,
                )
            )
        ],
    )
    with TestClient(app=hybrid_app) as client:
        assert csrf_config.cookie_name in client.get("/csrf").cookies
        assert client.post("/mutate", headers={"x-custom-token": "valid"}).status_code == 201

    assert isinstance(OwnedSessionBackend(middleware=_BareSessionProbe(), backend=object()).middleware, ASGIMiddleware)


def test_custom_mechanism_validation_and_openapi() -> None:
    """Verify header_credential constraints, OpenAPI scheme enforcement, and non-default mechanism checks."""
    verifier = _StaticHeaderVerifier()
    resolver = _CustomIdentityResolver()

    with pytest.raises(ImproperlyConfiguredException, match="Session-capable mechanisms"):
        AuthenticationMechanism(authenticator=verifier, resolver=resolver, session_capable=True, header_credential=True)
    with pytest.raises(ImproperlyConfiguredException, match="Cookie-scheme mechanisms"):
        AuthenticationMechanism(
            authenticator=verifier,
            resolver=resolver,
            scheme_name="CookieAuth",
            security_scheme=SecurityScheme(type="apiKey", name="session", security_scheme_in="cookie"),
            header_credential=True,
        )
    with pytest.raises(ImproperlyConfiguredException, match="must be configured together"):
        AuthenticationMechanism(authenticator=verifier, resolver=resolver, scheme_name="OnlyName")

    @get("/ping", auth=public())
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    missing_scheme = AuthenticationMechanism(authenticator=verifier, resolver=resolver)
    with pytest.raises(ImproperlyConfiguredException, match="no native OpenAPI security scheme"):
        Litestar(
            route_handlers=[ping],
            plugins=[SecurityPlugin(SecurityConfig[_User](slots=(_StaticHeaderSlot(),), mechanisms=(missing_scheme,)))],
        )

    class _PlainController(Controller):
        path = "/plain"

        @get("/")
        async def index(self) -> dict[str, str]:
            return {"ok": "true"}

    non_default = AuthenticationMechanism(
        authenticator=_NonDefaultHeaderVerifier(),
        resolver=resolver,
        scheme_name="ND",
        security_scheme=SecurityScheme(type="apiKey", name="X-ND", security_scheme_in="header"),
    )
    with pytest.raises(ImproperlyConfiguredException, match="default-participating mechanism"):
        Litestar(
            route_handlers=[_PlainController],
            plugins=[SecurityPlugin(SecurityConfig[_User](slots=(_StaticHeaderSlot(),), mechanisms=(non_default,)))],
        )


def test_opaque_bearer_catch_all_jose_isolation_and_openapi() -> None:
    """Verify catch-all opaque bearer accepts non-JOSE tokens, blocks JOSE headers locally, and omits bearerFormat."""
    assert GOOGLE_ISSUER == "https://accounts.google.com"
    assert GOOGLE_TOKENINFO_ENDPOINT == "https://oauth2.googleapis.com/tokeninfo"
    assert GOOGLE_USERINFO_ENDPOINT == "https://openidconnect.googleapis.com/v1/userinfo"
    assert {"introspection_endpoint", "userinfo_endpoint"} <= set(OIDCMetadata.__dataclass_fields__)
    assert OpaqueTokenCachePolicy(ttl=timedelta(seconds=60), maximum_entries=1024).maximum_entries == 1024
    assert (
        OpaqueTokenValidationConfig(issuer="https://idp.example.com", audiences=frozenset({"api"})).maximum_lifetime
        is None
    )

    fake_verifier = _FakeOpaqueVerifier()
    slot, mech = CompositeBearerConfig(
        mechanism_name="bearer",
        slots=(OpaqueTokenSlot(name="opaque", verifier=fake_verifier, prefixes=()),),
    ).build(opaque_resolver=_OpaqueUserResolver())

    @get("/me", auth=required("bearer"))
    async def me(current_user: CurrentUser[_User]) -> dict[str, str]:
        return {"id": current_user.id}

    app = Litestar(
        route_handlers=[me], plugins=[SecurityPlugin(SecurityConfig[_User](slots=(slot,), mechanisms=(mech,)))]
    )
    schemes = app.openapi_schema.components.security_schemes
    assert schemes is not None
    bearer_scheme = schemes["bearer"]
    assert isinstance(bearer_scheme, SecurityScheme)
    assert bearer_scheme.type == "http"
    assert bearer_scheme.scheme == "bearer"
    assert bearer_scheme.bearer_format is None

    malformed_jws = f"{_JWS_HEADER}.bad.sig"
    shaped_jws = f"{_JWS_HEADER}.{_JWS_PAYLOAD}.{_JWS_SIGNATURE}"
    jwe_token = f"{_JWE_HEADER}.cek.iv.cipher.tag"

    with TestClient(app=app) as client:
        ok_response = client.get("/me", headers={"Authorization": f"Bearer {_VALID_OPAQUE_SAMPLE}"})
        assert ok_response.status_code == 200
        assert ok_response.json() == {"id": f"{GOOGLE_ISSUER}:sub-123"}
        assert client.get("/me", headers={"Authorization": f"Bearer {malformed_jws}"}).status_code == 401
        assert client.get("/me", headers={"Authorization": f"Bearer {shaped_jws}"}).status_code == 401
        assert client.get("/me", headers={"Authorization": f"Bearer {jwe_token}"}).status_code == 401
        assert fake_verifier.calls == [_VALID_OPAQUE_SAMPLE]
    assert fake_verifier.closed is True


def test_opaque_bearer_prefixed_routing_and_overlap_checks() -> None:
    """Verify prefixed opaque bearer routing rejects overlapping prefixes, duplicate catch-alls, and API key overlap."""
    fake_verifier = _FakeOpaqueVerifier()
    slot, mech = CompositeBearerConfig(
        mechanism_name="bearer",
        slots=(OpaqueTokenSlot(name="opaque", verifier=fake_verifier, prefixes=(_OPAQUE_PREFIX,)),),
    ).build(opaque_resolver=_OpaqueUserResolver())

    @get("/me", auth=required("bearer"))
    async def me(current_user: CurrentUser[_User]) -> dict[str, str]:
        return {"id": current_user.id}

    app = Litestar(
        route_handlers=[me], plugins=[SecurityPlugin(SecurityConfig[_User](slots=(slot,), mechanisms=(mech,)))]
    )
    with TestClient(app=app) as client:
        assert client.get("/me", headers={"Authorization": f"Bearer {_VALID_OPAQUE_SAMPLE}"}).status_code == 200
        assert client.get("/me", headers={"Authorization": "Bearer other_tok"}).status_code == 401
        assert fake_verifier.calls == [_VALID_OPAQUE_SAMPLE]

    with pytest.raises(ImproperlyConfiguredException, match="overlaps with slot"):
        CompositeBearerConfig(
            mechanism_name="dup",
            slots=(
                OpaqueTokenSlot(name="a", verifier=fake_verifier, prefixes=("tok_",)),
                OpaqueTokenSlot(name="b", verifier=fake_verifier, prefixes=("tok_v2_",)),
            ),
        )
    with pytest.raises(ImproperlyConfiguredException, match="duplicates an unprefixed catch-all"):
        CompositeBearerConfig(
            mechanism_name="dup",
            slots=(
                OpaqueTokenSlot(name="a", verifier=fake_verifier, prefixes=()),
                OpaqueTokenSlot(name="b", verifier=fake_verifier, prefixes=()),
            ),
        )

    backend = InMemorySecurityBackend()
    overlap_slot, overlap_mech = CompositeBearerConfig(
        mechanism_name="bearer",
        slots=(OpaqueTokenSlot(name="overlap", verifier=fake_verifier, prefixes=("app_",)),),
    ).build(opaque_resolver=_OpaqueUserResolver())
    overlap_key_cfg = APIKeyConfig(
        store=backend.api_keys,
        pepper=b"k" * 32,
        prefix="app",
        accept_authorization_bearer=True,
        identity_resolver=_APIKeyResolver(),
    )
    with pytest.raises(ImproperlyConfiguredException, match="overlaps with an API key Bearer prefix"):
        Litestar(
            route_handlers=[PublicController],
            plugins=[
                SecurityPlugin(
                    SecurityConfig[_User](api_key=overlap_key_cfg, slots=(overlap_slot,), mechanisms=(overlap_mech,))
                )
            ],
        )


@pytest.mark.parametrize(
    "origin",
    ["https://[2001:0db8::1]", "https://api.example.com:0", "https://api.example.com:0443", "https://API.example.com"],
)
def test_iap_rejects_non_canonical_origins(origin: str) -> None:
    """Verify GoogleIAPRequestAudience rejects non-canonical HTTPS and IPv6 origins."""
    with pytest.raises(ImproperlyConfiguredException, match="origins are invalid"):
        GoogleIAPRequestAudience(origins=frozenset({origin}))


def test_iap_claims_frozendict_and_custom_sequence() -> None:
    """Verify FrozenDict immutability, federated GoogleIAPClaims, and custom Sequence support on SecurityConfig.iap."""
    frozen: Any = FrozenDict({"department": "eng"})
    assert json.loads(msgspec.json.encode(frozen)) == {"department": "eng"}
    with pytest.raises(TypeError, match="immutable"):
        frozen.__init__({"other": "v"})
    with pytest.raises(TypeError, match="immutable"):
        frozen.extra = 1

    claims = GoogleIAPClaims(
        subject=None,
        iam_principal="principal://agents.global.proj-123.agent.id.goog/ns/default/sa/worker",
        workforce_identity=GoogleIAPWorkforceIdentity(
            iam_principal="principal://iam.googleapis.com/locations/global/workforcePools/pool/subject/alice",
            workforce_pool_name="pool",
        ),
        additional_claims=FrozenDict({"department": "eng"}),
    )
    assert claims.spiffe_id == "principal://agents.global.proj-123.agent.id.goog/ns/default/sa/worker"
    assert claims.is_agent_identity is True
    assert claims.is_machine_principal is True

    fetcher = HttpxJWKSFetcher()
    try:
        iap = GoogleIAPConfig(
            name="google-iap-seq",
            issuer="https://cloud.google.com/iap",
            audience=GoogleIAPRequestAudience(origins=frozenset({"https://[2001:db8::1]"})),
            identity_resolver=_DummyIAPResolver(),
            jwks=_make_iap_jwks(fetcher),
        )
        assert SecurityConfig[_User](iap=_CustomSequence((iap,))).iap_configs == (iap,)
    finally:
        _close_fetcher(fetcher)


@pytest.mark.parametrize(
    "native_origin",
    ["about://localhost", "https://localhost", "javascript://localhost", "tauri://localhost:1234"],
)
def test_websocket_rejects_disallowed_native_origins(native_origin: str) -> None:
    """Verify WebSocketSecurityConfig rejects disallowed native origin schemes and ports."""
    with pytest.raises(ImproperlyConfiguredException, match="native"):
        WebSocketSecurityConfig(allowed_native_origins=frozenset({native_origin}))


def test_websocket_origins_credential_expiry_and_close_codes() -> None:
    """Verify port-0 HTTP(S) rejection, credential_expires_at separation, and WebSocket close codes."""
    with pytest.raises(ImproperlyConfiguredException, match=r"HTTP\(S\)"):
        WebSocketSecurityConfig(allowed_origins=frozenset({"https://trusted.example:0"}))

    ws_cfg = WebSocketSecurityConfig(
        allowed_origins=frozenset({"https://app.example.com"}),
        allowed_native_origins=frozenset({"tauri://localhost"}),
    )
    assert ws_cfg.allowed_native_origins == frozenset({"tauri://localhost"})
    issued_at = datetime.now(UTC)
    expires_at = issued_at + timedelta(seconds=30)
    token_id = base64.urlsafe_b64encode(b"u" * 16).decode("ascii").rstrip("=")
    unbounded = WebSocketConnectAuthorization(
        connect_token_id=token_id,
        digest=b"u" * 32,
        subject_id="user-1",
        security_epoch=0,
        route_name="reports.socket",
        origin="tauri://localhost",
        restrictions=CredentialRestrictions(),
        policy_fingerprint="f" * 64,
        issued_at=issued_at,
        expires_at=expires_at,
        credential_expires_at=None,
    )
    defaulted = WebSocketConnectAuthorization(
        connect_token_id=token_id,
        digest=b"u" * 32,
        subject_id="user-1",
        security_epoch=0,
        route_name="reports.socket",
        origin="https://app.example.com",
        restrictions=CredentialRestrictions(),
        policy_fingerprint="f" * 64,
        issued_at=issued_at,
        expires_at=expires_at,
    )
    assert unbounded.credential_expires_at is None
    assert defaulted.credential_expires_at == expires_at
    codes = WebSocketCloseCodes()
    assert (codes.unauthenticated, codes.unauthorized, codes.verification_unavailable) == (4401, 4403, 1013)
    assert callable(issue_websocket_connect_token)
    assert callable(WebSocketConnectTokenIssuer)
    assert callable(WebSocketConnectTokenService)


def test_accounts_and_apikey_bearer_contracts() -> None:
    """Verify revocation wiring, rate-limit keys, passkey defaults, MFA fields, and API key bearer OpenAPI."""
    assert callable(AccessTokenRevocationStore.is_access_token_revoked)
    assert "access_token_revocation" in inspect.signature(LocalAuth.tokens).parameters
    assert "access_token_revocation" in inspect.signature(LocalAuth.hybrid).parameters
    assert "access_token_revocation" in {f.name for f in dataclasses.fields(LocalAuthConfig)}
    assert "revocation" in {f.name for f in dataclasses.fields(LocalBearerIdentityResolver)}
    assert {operations.LOGIN, operations.LOGIN_MFA, operations.REFRESH_ROTATE} <= operations.RATE_LIMITED_OPERATIONS
    assert {f.name: f for f in dataclasses.fields(PasskeyConfig)}["discoverable_authentication"].default is True
    assert MFARequired(
        challenge="c1",
        account_id="u1",
        expires_at=datetime.now(UTC),
        methods=frozenset({"totp"}),
        totp_method_ids=("t1",),
    ).totp_method_ids == ("t1",)
    assert callable(request_transport_binding)
    assert callable(StepUpOAuthAuthorizer.from_step_up_service)

    backend = InMemorySecurityBackend()
    api_key_app = Litestar(
        route_handlers=[PublicController],
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    api_key=APIKeyConfig(
                        store=backend.api_keys,
                        pepper=b"k" * 32,
                        prefix="app",
                        accept_authorization_bearer=True,
                        identity_resolver=_APIKeyResolver(),
                    )
                )
            )
        ],
    )
    schemes = api_key_app.openapi_schema.components.security_schemes
    assert schemes is not None
    assert {"APIKey", "APIKeyBearer"} <= set(schemes)


def test_jwks_oauth_apple_and_untyped_jwt_contracts() -> None:
    """Verify JWKS loopback bool check, aware_utc, Apple/form_post helpers, PKCE, and untyped JWT opt-in."""
    with pytest.raises(ImproperlyConfiguredException, match="must be a boolean"):
        HttpxJWKSFetcher(allow_loopback_http=cast("Any", "yes"))
    loopback_fetcher = HttpxJWKSFetcher(allow_loopback_http=True)
    try:
        assert issubclass(FakeOAuthHTTPTransport, httpx2.AsyncBaseTransport)
        assert aware_utc(datetime(2026, 12, 14, 12, 0, tzinfo=UTC)).tzinfo == UTC
        with pytest.raises(ValueError, match="timezone-aware"):
            aware_utc(datetime(2026, 12, 14, 12, 0))
        assert b"pkce" in oauth_transaction_associated_data(b"a" * 32, b"b" * 32, "apple", purpose="pkce")

        native_only = AppleOAuthProvider(
            client_id="com.example.ios",
            jwks=CachedJWKSProvider(entries=[apple_jwks_source()], fetcher=loopback_fetcher, fetcher_owned=True),
        )
        with pytest.raises(ImproperlyConfiguredException, match="web-capable AppleOAuthProvider"):
            OAuthProviderRegistration.apple(provider=native_only, redirect_uri="https://app.example.com/callback")
    finally:
        _close_fetcher(loopback_fetcher)

    assert (APPLE_ISSUER, APPLE_JWKS_URI) == ("https://appleid.apple.com", "https://appleid.apple.com/auth/keys")
    assert (APPLE_AUTHORIZATION_ENDPOINT, APPLE_TOKEN_ENDPOINT, APPLE_REVOCATION_ENDPOINT) == (
        "https://appleid.apple.com/auth/authorize",
        "https://appleid.apple.com/auth/token",
        "https://appleid.apple.com/auth/revoke",
    )
    assert frozenset({"name", "email"}) == APPLE_DEFAULT_SCOPES
    assert APPLE_PRIVATE_RELAY_DOMAIN == "privaterelay.appleid.com"
    assert is_private_relay_email("anon@privaterelay.appleid.com") is True
    assert parse_apple_user('{"name": {"firstName": "Ada", "lastName": "Lovelace"}}').display_name == "Ada Lovelace"
    assert AppleNativeUser(first_name="Ada", last_name="Lovelace").to_profile().display_name == "Ada Lovelace"
    sample_id_token = "-".join(("redacted", "tok"))
    assert sample_id_token not in repr(AppleNativeExchange(identity_token=sample_id_token))
    assert "secret" not in repr(OAuthFormPostCallback(state="secret-s", code="secret-c"))
    assert oauth_binding_cookie("tok", samesite="none").samesite == "none"
    assert {e.value for e in AppleServerNotificationEventType} == {
        "email-disabled",
        "email-enabled",
        "consent-revoked",
        "account-delete",
    }
    assert AppleServerNotificationPayload(payload="p").payload == "p"
    assert callable(AppleClientSecretSigner.mint)
    assert "exchange_authorization_code" in dir(OAuthProviderClient)
    assert "response_modes" in dir(OAuthLifecycleService)
    assert inspect.signature(OAuthConfig).parameters["callback_redirect"].default is True

    idp_base = "https://idp.example.com"
    with pytest.raises(ImproperlyConfiguredException, match="require PKCE"):
        OAuthEndpointConfig(
            name="public-no-pkce",
            client_id="cid",
            client_secret=None,
            client_auth=OAuthClientAuth.NONE,
            authorization_endpoint=f"{idp_base}/authorize",
            token_endpoint=f"{idp_base}/token",
            revocation_endpoint=None,
            allowed_scopes=frozenset({"openid"}),
            required_scopes=frozenset({"openid"}),
            use_pkce=False,
        )
    assert (
        JWTValidationConfig(
            issuer="https://auth.example.com",
            audiences=frozenset({"https://api.example.com"}),
            algorithms=frozenset({"RS256"}),
            access_token_profile=True,
            allow_missing_token_type=True,
        ).allow_missing_token_type
        is True
    )
    with pytest.raises(ImproperlyConfiguredException, match="missing token type opt-in is invalid"):
        JWTValidationConfig(
            issuer="https://auth.example.com",
            audiences=frozenset({"https://api.example.com"}),
            algorithms=frozenset({"RS256"}),
            access_token_profile=False,
            allow_missing_token_type=True,
        )
    assert (
        BearerSlotSelector(
            issuers=frozenset({"https://auth.example.com"}), allow_missing_token_type=True
        ).allow_missing_token_type
        is True
    )
