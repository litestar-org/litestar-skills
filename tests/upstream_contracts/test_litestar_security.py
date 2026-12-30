"""Upstream contract tests for litestar-security."""

import base64
import dataclasses
import inspect
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, cast, overload

import httpx2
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
    AppleServerNotificationVerifier,
    AssuranceRequirement,
    AssuranceTrait,
    Authenticated,
    AuthenticationEvidence,
    AuthenticationMechanism,
    AuthenticationOutcome,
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
    SecurityContext,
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
from litestar_security._cli import routes_command, security_group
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
    CachedOpaqueTokenVerifier,
    GoogleIAPClaims,
    GoogleIAPConfig,
    GoogleIAPRequestAudience,
    GoogleIAPWorkforceIdentity,
    GoogleTokenInfoVerifier,
    HttpxJWKSFetcher,
    JWKSJWTVerifier,
    JWKSSource,
    LocalKeyRing,
    OAuthConfig,
    OAuthIntrospectionVerifier,
    OpaqueTokenCachePolicy,
    OpaqueTokenClaims,
    OpaqueTokenSlot,
    OpaqueTokenValidationConfig,
    OpaqueTokenVerifier,
    ProtectedResourceConfig,
    SyncOpaqueTokenVerifier,
    apple_jwks_source,
    is_private_relay_email,
    normalize_opaque_verifier,
    parse_apple_user,
)
from litestar_security.providers.jwt import (
    BearerSlotSelector,
    BearerTokenSlot,
    CompositeBearerConfig,
    JWTValidationConfig,
    extend_composite_bearer,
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
    FakeOAuthProvider,
    InMemorySecurityBackend,
    assert_api_key_store_conformance,
    assert_oauth_transaction_protector_conformance,
    assert_rate_limiter_conformance,
    assert_secret_protector_conformance,
    assert_security_backend_conformance,
    assert_session_registry_conformance,
    assert_websocket_connect_token_store_conformance,
)


@dataclasses.dataclass
class _User:
    id: str


class _CustomSequence(Sequence[GoogleIAPConfig[_User]]):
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
    name = "static-header"

    def extract(self, connection: ASGIConnection[Any, Any, Any, Any]) -> CredentialExtraction[str]:
        token = connection.headers.get("x-custom-token")
        return PresentedCredential(value=token) if token is not None else NoCredentials()


class _StaticHeaderVerifier:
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


class _CustomIdentityResolver:
    async def resolve(self, claims: str) -> Principal[_User] | InvalidCredentials | VerificationUnavailable:
        return Principal(id=claims, user=_User(id=claims))


class _BareSessionProbe(ASGIMiddleware):
    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        await next_app(scope, receive, send)


_OPAQUE_PREFIX = "opaque_"
_VALID_OPAQUE_SAMPLE = "opaque_valid"


class _FakeOpaqueVerifier:
    """Minimal async opaque verifier recording calls and supporting aclose()."""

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
                mechanism="google-oauth", slot="google-oauth", authenticated_at=datetime.now(UTC)
            ),
        )

    async def aclose(self) -> None:
        self.closed = True


class _OpaqueUserResolver:
    async def resolve(self, claims: OpaqueTokenClaims) -> IdentityResolution[_User]:
        key = f"{claims.issuer}:{claims.subject}"
        return Principal(id=key, display_name=claims.email if claims.email_verified else key, user=_User(id=key))


def test_policies_guards_config_and_retired_names() -> None:
    """Verify policy helpers, guard predicates, SecurityConfig fields, and absence of retired names."""
    for helper in (public, required, any_of, all_of, at_least, optional, exclude, mechanism):
        assert callable(helper)
    for predicate in (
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
    ):
        assert callable(predicate)
    assert AssuranceRequirement(methods=frozenset({"totp"}), traits=frozenset({AssuranceTrait.PHISHING_RESISTANT}))
    assert AuthorizationDecision(granted=True).granted is True
    assert AUTH_POLICY_OPT_KEY == "auth"
    assert issubclass(PublicController, SecureController)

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
    assert {"Principal", "CurrentUser", "SecurityContext"} and CurrentUser is not None and SecurityContext is not None

    for legacy_name in ("guard_all_of", "guard_any_of", "guard_at_least", "guard_one_of", "requires_team_role"):
        assert not hasattr(accounts, legacy_name)
        assert not hasattr(providers, legacy_name)
        assert not hasattr(testing, legacy_name)

    for conformance_helper in (
        assert_api_key_store_conformance,
        assert_oauth_transaction_protector_conformance,
        assert_rate_limiter_conformance,
        assert_secret_protector_conformance,
        assert_security_backend_conformance,
        assert_session_registry_conformance,
        assert_websocket_connect_token_store_conformance,
    ):
        assert callable(conformance_helper)
    assert security_group is not None and routes_command is not None and "routes" in security_group.commands


def test_reserved_dependencies_well_known_and_csrf_rules() -> None:
    """Verify reserved deps, ProtectedResourceConfig conflicts, PublicController CSRF, and QUERY safe method."""
    assert frozenset({"GET", "HEAD", "OPTIONS", "QUERY"}) == SAFE_HTTP_METHODS
    assert CSRF_INTERNAL_EXCLUDE_KEY == "litestar_security_internal_csrf_exclude"
    assert CSRF_REQUIRED_OPT_KEY == "csrf_required"
    assert OAUTH_BINDING_COOKIE_NAME == "__Host-litestar-security-oauth"

    @get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    excluded_router = Router(path="/internal", route_handlers=[ping], opt={"exclude_from_auth": True})
    app = Litestar(route_handlers=[excluded_router], plugins=[SecurityPlugin(SecurityConfig[_User]())])
    assert set(app.dependencies) == {"principal", "security_context", "current_user", "websocket_connect_tokens"}

    nonce_app = Litestar(
        route_handlers=[excluded_router],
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

    @get("/csrf", auth=public(issue_csrf_cookie=True))
    async def bootstrap_csrf() -> dict[str, bool]:
        return {"ok": True}

    @post("/mutate", auth=required("static-header"))
    async def mutate() -> dict[str, bool]:
        return {"ok": True}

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

    with pytest.raises(ImproperlyConfiguredException, match="must be configured together"):
        AuthenticationMechanism(
            authenticator=_StaticHeaderVerifier(), resolver=_CustomIdentityResolver(), scheme_name="OnlyName"
        )

    class _PlainController(Controller):
        path = "/plain"

        @get("/")
        async def index(self) -> dict[str, str]:
            return {"ok": "true"}

    non_default: AuthenticationMechanism[Any, str, _User] = AuthenticationMechanism(
        authenticator=cast(
            "Any",
            type(
                "_NonDefault",
                (),
                {
                    "name": "nd",
                    "slot": "static-header",
                    "participates_by_default": False,
                    "authenticate": _StaticHeaderVerifier.authenticate,
                },
            )(),
        ),
        resolver=_CustomIdentityResolver(),
        scheme_name="ND",
        security_scheme=SecurityScheme(type="apiKey", name="X-ND", security_scheme_in="header"),
    )
    with pytest.raises(ImproperlyConfiguredException, match="default-participating mechanism"):
        Litestar(
            route_handlers=[_PlainController],
            plugins=[SecurityPlugin(SecurityConfig[_User](slots=(_StaticHeaderSlot(),), mechanisms=(non_default,)))],
        )


def test_opaque_bearer_and_oidc_discovery_0130() -> None:
    """Verify 0.13.0 opaque OAuth 2.0 bearer slots, JOSE isolation, OpenAPI format, overlap checks, and OIDC fields."""
    assert GOOGLE_ISSUER == "https://accounts.google.com"
    assert GOOGLE_TOKENINFO_ENDPOINT == "https://oauth2.googleapis.com/tokeninfo"
    assert GOOGLE_USERINFO_ENDPOINT == "https://openidconnect.googleapis.com/v1/userinfo"
    assert {"introspection_endpoint", "userinfo_endpoint"} <= set(OIDCMetadata.__dataclass_fields__)

    for sym in (
        OpaqueTokenClaims,
        OpaqueTokenValidationConfig,
        OpaqueTokenVerifier,
        SyncOpaqueTokenVerifier,
        normalize_opaque_verifier,
        OpaqueTokenSlot,
        GoogleTokenInfoVerifier,
        OAuthIntrospectionVerifier,
        CachedOpaqueTokenVerifier,
        OpaqueTokenCachePolicy,
        extend_composite_bearer,
    ):
        assert sym is not None

    cache_policy = OpaqueTokenCachePolicy(ttl=timedelta(seconds=60), maximum_entries=1024)
    assert cache_policy.ttl == timedelta(seconds=60)
    assert cache_policy.maximum_entries == 1024
    assert (
        OpaqueTokenValidationConfig(issuer="https://idp.example.com", audiences=frozenset({"api"})).maximum_lifetime
        is None
    )

    fake_verifier = _FakeOpaqueVerifier()
    slot, mech = CompositeBearerConfig(
        mechanism_name="bearer",
        slots=(OpaqueTokenSlot(name="google-oauth", verifier=fake_verifier, prefixes=(_OPAQUE_PREFIX,)),),
    ).build(opaque_resolver=_OpaqueUserResolver())

    @get("/me", auth=required("bearer"))
    async def me(current_user: CurrentUser[_User]) -> dict[str, str]:
        return {"id": current_user.id}

    app = Litestar(
        route_handlers=[me], plugins=[SecurityPlugin(SecurityConfig[_User](slots=(slot,), mechanisms=(mech,)))]
    )
    schemes = app.openapi_schema.components.security_schemes
    assert schemes is not None
    bearer_scheme = next(iter(schemes.values()))
    assert getattr(bearer_scheme, "bearer_format", None) is None

    with TestClient(app=app) as client:
        assert client.get("/me", headers={"Authorization": f"Bearer {_VALID_OPAQUE_SAMPLE}"}).status_code == 200
        assert client.get("/me", headers={"Authorization": "Bearer e30.bad.sig"}).status_code == 401
        assert fake_verifier.calls == [_VALID_OPAQUE_SAMPLE]
    assert fake_verifier.closed is True

    with pytest.raises(ImproperlyConfiguredException):
        CompositeBearerConfig(
            mechanism_name="dup",
            slots=(
                OpaqueTokenSlot(name="a", verifier=fake_verifier, prefixes=("tok_",)),
                OpaqueTokenSlot(name="b", verifier=fake_verifier, prefixes=("tok_v2_",)),
            ),
        )

    backend = InMemorySecurityBackend()

    class _APIKeyResolver:
        async def resolve(self, claims: Any) -> IdentityResolution[_User]:
            return Principal(id=claims.subject_id, user=_User(id=claims.subject_id))

    overlap_slot, overlap_mech = CompositeBearerConfig(
        mechanism_name="bearer",
        slots=(OpaqueTokenSlot(name="overlap", verifier=fake_verifier, prefixes=("ya29",)),),
    ).build(opaque_resolver=_OpaqueUserResolver())
    overlap_key_cfg = APIKeyConfig(
        store=backend.api_keys,
        pepper=b"k" * 32,
        prefix="ya29",
        accept_authorization_bearer=True,
        identity_resolver=_APIKeyResolver(),
    )
    with pytest.raises(ImproperlyConfiguredException, match="overlap"):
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
def test_iap_canonical_origins_and_frozendict(origin: str) -> None:
    """Verify GoogleIAPRequestAudience canonical origin enforcement and FrozenDict immutability."""
    with pytest.raises(ImproperlyConfiguredException):
        GoogleIAPRequestAudience(origins=frozenset({origin}))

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
    assert claims.is_agent_identity is True and claims.is_machine_principal is True

    class _DummyIAPResolver:
        async def resolve(self, claims: GoogleIAPClaims) -> IdentityResolution[_User]:
            del claims
            return NoCredentials()

    jwks = CachedJWKSProvider(
        entries=[
            JWKSSource(
                issuer="https://cloud.google.com/iap",
                jwks_uri="https://www.gstatic.com/iap/verify/public_key-jwk",
                algorithms=frozenset({"ES256"}),
            )
        ],
        fetcher=HttpxJWKSFetcher(),
        fetcher_owned=True,
    )
    iap = GoogleIAPConfig(
        name="google-iap-seq",
        issuer="https://cloud.google.com/iap",
        audience=GoogleIAPRequestAudience(origins=frozenset({"https://[2001:db8::1]"})),
        identity_resolver=_DummyIAPResolver(),
        jwks=jwks,
    )
    assert SecurityConfig[_User](iap=_CustomSequence((iap,))).iap_configs == (iap,)


@pytest.mark.parametrize(
    "native_origin",
    ["about://localhost", "https://localhost", "javascript://localhost", "tauri://localhost:1234"],
)
def test_websocket_origins_tokens_and_close_codes(native_origin: str) -> None:
    """Verify WebSocket origin validation, credential_expires_at separation, and close codes."""
    with pytest.raises(ImproperlyConfiguredException, match="native"):
        WebSocketSecurityConfig(allowed_native_origins=frozenset({native_origin}))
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
    assert unbounded.credential_expires_at is None
    codes = WebSocketCloseCodes()
    assert (codes.unauthenticated, codes.unauthorized, codes.verification_unavailable) == (4401, 4403, 1013)
    assert (
        callable(issue_websocket_connect_token)
        and callable(WebSocketConnectTokenIssuer)
        and callable(WebSocketConnectTokenService)
    )


def test_accounts_apikey_jwks_oauth_apple_and_jwt_contracts() -> None:
    """Verify local revocation, API key bearer OpenAPI, JWKS loopback, Apple/form_post, and untyped JWT opt-in."""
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

    class _APIKeyResolver:
        async def resolve(self, claims: Any) -> IdentityResolution[_User]:
            return Principal(id=claims.subject_id, user=_User(id=claims.subject_id))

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
    assert schemes is not None and {"APIKey", "APIKeyBearer"} <= set(schemes)

    assert HttpxJWKSFetcher(allow_loopback_http=True) is not None
    assert issubclass(FakeOAuthHTTPTransport, httpx2.AsyncBaseTransport)
    assert FakeOAuthProvider is not None
    assert aware_utc(datetime(2026, 12, 14, 12, 0, tzinfo=UTC)).tzinfo == UTC
    assert b"pkce" in oauth_transaction_associated_data(b"a" * 32, b"b" * 32, "apple", purpose="pkce")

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
    assert callable(AppleClientSecretSigner.mint) and AppleServerNotificationVerifier is not None
    assert "exchange_authorization_code" in dir(OAuthProviderClient)
    assert "response_modes" in dir(OAuthLifecycleService)
    assert inspect.signature(OAuthConfig).parameters["callback_redirect"].default is True

    native_only = AppleOAuthProvider(
        client_id="com.example.ios",
        jwks=CachedJWKSProvider(entries=[apple_jwks_source()], fetcher=HttpxJWKSFetcher()),
    )
    with pytest.raises((ValueError, ImproperlyConfiguredException)):
        OAuthProviderRegistration.apple(provider=native_only, redirect_uri="https://app.example.com/callback")

    idp_base = "https://idp.example.com"
    with pytest.raises((ValueError, ImproperlyConfiguredException)):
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
    with pytest.raises(ImproperlyConfiguredException):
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
    assert BearerTokenSlot is not None and JWKSJWTVerifier is not None and LocalKeyRing is not None
    assert {"MFAConfig": MFAConfig, "csp_nonce": csp_nonce}
