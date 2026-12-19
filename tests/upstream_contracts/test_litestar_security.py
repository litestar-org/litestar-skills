"""Upstream contract verification for litestar-security 0.12.1."""

import base64
import dataclasses
import inspect
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from typing import Any, ClassVar, cast, overload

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
    AppleNativeExchangeOutcome,
    AppleNativeUser,
    AppleOAuthProvider,
    AppleServerNotification,
    AppleServerNotificationEventType,
    AppleServerNotificationPayload,
    AppleServerNotificationVerifier,
    AppleUserName,
    AppleUserProfile,
    AssuranceRequirement,
    AssuranceTrait,
    Authenticated,
    AuthenticationEvidence,
    AuthenticationMechanism,
    AuthenticationOutcome,
    AuthenticationPolicy,
    AuthorizationPredicate,
    AuthorizationSnapshot,
    ContentSecurityPolicy,
    CredentialExtraction,
    CredentialRestrictions,
    CredentialVerifier,
    CSPMode,
    CurrentUser,
    ExternalCSRF,
    IdentityResolution,
    InvalidCredentials,
    MFAConfig,
    NoCredentials,
    OAuthFormPostCallback,
    PasskeyConfig,
    PresentedCredential,
    Principal,
    PublicController,
    RaisedErrorSchema,
    RouteDocs,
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
    LocalAccountState,
    LocalAuth,
    LocalAuthConfig,
    LocalBearerIdentityResolver,
    MFARequired,
    OperationMessage,
    RateLimitPolicy,
    RegistrationMode,
    RegistrationPolicy,
    ResolvedUserAuthSession,
    SecurityEvent,
    SecurityEventSink,
    SessionBindingConfig,
    UserAuthSession,
    UserAuthSessionResolver,
    VerificationOutcome,
    VerificationStatus,
    VerifiedPasskeyAuthentication,
    operations,
)
from litestar_security.accounts._sessions import request_transport_binding
from litestar_security.authentication import AUTH_POLICY_OPT_KEY, OwnedSessionBackend
from litestar_security.guards import AuthorizationDecision
from litestar_security.providers import (
    APIKeyCodec,
    APIKeyConfig,
    APIKeyService,
    APIKeyState,
    CachedJWKSProvider,
    GoogleIAPClaims,
    GoogleIAPConfig,
    GoogleIAPExternalIdentity,
    GoogleIAPRequestAudience,
    GoogleIAPWorkforceIdentity,
    HttpxJWKSFetcher,
    JWKSFetchOutcome,
    JWKSFetchTarget,
    JWKSJWTVerifier,
    JWKSSource,
    LocalJWKSConfig,
    LocalKeyRing,
    OAuthConfig,
    ProtectedResourceConfig,
    ServiceTokenConfig,
    SigningKey,
    apple_jwks_source,
    is_private_relay_email,
    parse_apple_user,
)
from litestar_security.providers.jwt import (
    BearerSlotSelector,
    BearerTokenSlot,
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
from litestar_security.testing import (
    BackendBarrier,
    FakeClock,
    FakeOAuthHTTPTransport,
    FakeOAuthProvider,
    InMemorySecurityBackend,
    OAuthRequestObservation,
    StoreConformanceFactories,
    assert_api_key_store_conformance,
    assert_oauth_transaction_protector_conformance,
    assert_rate_limiter_conformance,
    assert_secret_protector_conformance,
    assert_security_backend_conformance,
    assert_session_registry_conformance,
    assert_websocket_connect_token_store_conformance,
)


def test_litestar_security_060_version() -> None:
    """Verify installed library version matches the upstream 0.12.1 release."""
    assert version("litestar-security") == "0.12.1"


def test_litestar_security_060_authorization_predicates_and_combinators() -> None:
    """Verify all guard predicates and combinators are callable and return predicates."""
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
        assert isinstance(predicate, AuthorizationPredicate) or callable(predicate)

    assert AssuranceRequirement(methods=frozenset({"totp"}), traits=frozenset({AssuranceTrait.PHISHING_RESISTANT}))
    assert callable(requires_role)
    assert callable(requires_scope)
    assert callable(requires_capability)
    assert callable(requires_tenant)
    assert callable(requires_tenant_role)
    assert callable(requires_assurance)
    assert callable(requires_all_of)
    assert callable(requires_any_of)
    assert callable(requires_at_least)
    assert callable(requires_one_of)
    assert AuthorizationDecision(granted=True).granted is True
    assert AUTH_POLICY_OPT_KEY == "auth"
    assert csp_nonce is not None


def test_litestar_security_060_authentication_policy_helpers() -> None:
    """Verify authentication policy helpers and mechanism combinators."""
    for helper in (
        public,
        required,
        any_of,
        all_of,
        at_least,
        optional,
        exclude,
        mechanism,
    ):
        assert callable(helper)


def test_litestar_security_060_config_and_snapshot_contract() -> None:
    """Verify SecurityConfig, AuthorizationSnapshot, Principal, and SecurityContext schemas."""
    config_params = inspect.signature(SecurityConfig).parameters
    expected_config_params = {
        "slots",
        "mechanisms",
        "max_openapi_combinations",
        "external_csrf",
        "exclude_opt_key",
        "exclude",
        "require_default",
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
        "wire_forbid_unknown_fields",
        "raised_error_schema",
    }
    assert expected_config_params <= set(config_params)

    mfa_fields = {f.name for f in dataclasses.fields(MFAConfig)}
    assert {"store", "step_up_store", "secret_protector", "require_at_login", "login_challenge_store"} <= mfa_fields
    assert CredentialVerifier is not None
    assert WebSocketConnectAuthorization is not None
    assert OAuthConfig is not None
    assert APIKeyConfig is not None
    assert APIKeyService is not None
    assert APIKeyCodec is not None
    assert APIKeyState is not None
    assert GoogleIAPConfig is not None
    assert GoogleIAPClaims is not None
    assert GoogleIAPExternalIdentity is not None
    assert GoogleIAPRequestAudience is not None
    assert GoogleIAPWorkforceIdentity is not None
    assert JWKSJWTVerifier is not None
    assert IdentityResolution is not None
    assert NoCredentials in getattr(IdentityResolution, "__args__", ())
    assert CachedJWKSProvider is not None
    assert HttpxJWKSFetcher is not None
    assert JWKSSource is not None
    assert JWKSFetchOutcome is not None
    assert JWKSFetchTarget is not None
    assert PasskeyConfig is not None
    assert ProtectedResourceConfig is not None
    assert LocalJWKSConfig is not None
    assert LocalKeyRing is not None
    assert SigningKey is not None
    assert ServiceTokenConfig is not None
    assert ExternalCSRF is not None
    assert RouteDocs is not None
    assert RaisedErrorSchema is not None
    assert AuthenticationEvidence is not None
    assert LocalAccountState is not None
    assert OperationMessage is not None
    assert RateLimitPolicy is not None
    assert RegistrationMode is not None
    assert RegistrationPolicy is not None
    assert ResolvedUserAuthSession is not None
    assert SecurityEvent is not None
    assert SecurityEventSink is not None
    assert SessionBindingConfig is not None
    assert UserAuthSession is not None
    assert UserAuthSessionResolver is not None
    assert VerificationOutcome is not None
    assert VerificationStatus is not None

    expected_account_exports = {
        "AESGCMSecretProtector",
        "Argon2PasswordHasher",
        "LocalAuth",
        "LocalAuthSecrets",
        "PasskeyAssertionStatus",
        "PasskeyMetadata",
        "RecoveryCodePepper",
        "SecretProtectorKey",
        "StepUpGrantState",
        "WebAuthnVerificationError",
        "build_local_auth_routes",
        "build_mfa_routes",
        "forwarded_client_key",
    }
    assert expected_account_exports <= set(accounts.__all__)

    assert BackendBarrier is not None
    assert FakeClock is not None
    assert OAuthRequestObservation is not None
    assert StoreConformanceFactories is not None
    assert callable(assert_api_key_store_conformance)
    assert callable(assert_oauth_transaction_protector_conformance)
    assert callable(assert_rate_limiter_conformance)
    assert callable(assert_secret_protector_conformance)
    assert callable(assert_security_backend_conformance)
    assert callable(assert_session_registry_conformance)

    forbidden_legacy_names = (
        "guard_all_of",
        "guard_any_of",
        "guard_at_least",
        "guard_one_of",
        "require_all_of",
        "require_any_of",
        "require_assurance",
        "require_at_least",
        "require_authenticated",
        "require_capability",
        "require_one_of",
        "require_role",
        "require_scope",
        "require_team_role",
        "require_tenant",
        "requires_not",
        "requires_team_role",
        "not_guard",
    )
    for legacy_name in forbidden_legacy_names:
        assert not hasattr(accounts, legacy_name)
        assert not hasattr(providers, legacy_name)
        assert not hasattr(testing, legacy_name)

    snapshot_fields = {f.name for f in dataclasses.fields(AuthorizationSnapshot)}
    expected_snapshot_fields = {
        "roles",
        "scopes",
        "capabilities",
        "tenant_roles",
        "tenant_ids",
        "resources",
        "attributes",
    }
    assert expected_snapshot_fields <= snapshot_fields

    principal_members = set(dir(Principal))
    assert {"is_authenticated", "require_user", "id", "display_name", "user"} <= principal_members
    assert CurrentUser is not None
    assert SecurityContext is not None

    headers_hardened = SecurityHeadersConfig.hardened()
    assert isinstance(headers_hardened, SecurityHeadersConfig)
    headers_fields = {f.name for f in dataclasses.fields(SecurityHeadersConfig)}
    assert headers_fields == {"static", "csp"}
    csp_fields = {f.name for f in dataclasses.fields(ContentSecurityPolicy)}
    assert {"directives", "mode", "nonce_directives"} <= csp_fields
    assert CSPMode.ENFORCE.value == "enforce"
    assert CSPMode.REPORT_ONLY.value == "report-only"
    assert ContentSecurityPolicy is not None

    assert issubclass(PublicController, SecureController)
    websocket_fields = {field.name for field in dataclasses.fields(WebSocketSecurityConfig)}
    assert {"connect_token_store", "current_security_epoch", "allowed_origins"} <= websocket_fields


class _AuthorizationResolver:
    async def resolve(self, principal: Principal["_User"]) -> AuthorizationSnapshot:
        return AuthorizationSnapshot()


def test_litestar_security_060_authorization_resolver_protocol() -> None:
    """Verify authorization resolvers provide an async ``resolve`` method."""
    resolver = _AuthorizationResolver()
    config: SecurityConfig[_User] = SecurityConfig(authorization_resolver=resolver)

    assert callable(resolver.resolve)
    assert config.authorization_resolver is resolver
    assert isinstance(InvalidCredentials(), InvalidCredentials)
    assert isinstance(VerificationUnavailable(), VerificationUnavailable)


@dataclasses.dataclass
class _User:
    id: str


def test_litestar_security_060_reserved_dependency_keys_and_layer_exclusions() -> None:
    """Verify standard dependency keys, csp_nonce registration, and layer-level exclude_from_auth support."""

    @get("/ping")
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    excluded_router = Router(path="/internal", route_handlers=[ping], opt={"exclude_from_auth": True})
    config: SecurityConfig[_User] = SecurityConfig()
    plugin: SecurityPlugin[_User] = SecurityPlugin(config=config)
    app = Litestar(route_handlers=[excluded_router], plugins=[plugin])
    assert set(app.dependencies) == {
        "principal",
        "security_context",
        "current_user",
        "websocket_connect_tokens",
    }

    nonce_headers = SecurityHeadersConfig(
        csp=ContentSecurityPolicy(
            directives={"default-src": ["'self'"], "script-src": ["'self'"]},
            mode=CSPMode.ENFORCE,
            nonce_directives=("script-src",),
        ),
    )
    nonce_config: SecurityConfig[_User] = SecurityConfig(headers=nonce_headers)
    nonce_plugin: SecurityPlugin[_User] = SecurityPlugin(config=nonce_config)
    nonce_app = Litestar(
        route_handlers=[excluded_router],
        plugins=[nonce_plugin],
    )
    assert "csp_nonce" in nonce_app.dependencies


def test_litestar_security_060_well_known_routes_and_protected_resource() -> None:
    """Verify ProtectedResourceConfig, public .well-known router registration, and exclusion conflicts."""

    @get("/openid-configuration")
    async def openid_configuration() -> dict[str, str]:
        return {"issuer": "https://auth.example.com"}

    well_known_router = Router(
        path="/.well-known",
        route_handlers=[openid_configuration],
        opt={"auth": public()},
    )
    protected_resource = ProtectedResourceConfig(
        resource="https://api.example.com",
        authorization_servers=("https://auth.example.com",),
        scopes_supported=("read:orders",),
        register_route=True,
    )
    config: SecurityConfig[_User] = SecurityConfig(protected_resource=protected_resource)
    plugin: SecurityPlugin[_User] = SecurityPlugin(config=config)
    app = Litestar(
        route_handlers=[well_known_router],
        plugins=[plugin],
    )
    registered_paths = {route.path for route in app.routes}
    assert "/.well-known/oauth-protected-resource" in registered_paths
    assert "/.well-known/openid-configuration" in registered_paths

    conflict_config: SecurityConfig[_User] = SecurityConfig(
        protected_resource=protected_resource,
        exclude=[r"^/\.well-known"],
    )
    conflict_plugin: SecurityPlugin[_User] = SecurityPlugin(config=conflict_config)
    with pytest.raises(ImproperlyConfiguredException, match="matches a security exclusion pattern"):
        Litestar(route_handlers=[well_known_router], plugins=[conflict_plugin])

    delegated_resource = ProtectedResourceConfig(
        resource="https://api.example.com",
        authorization_servers=("https://auth.example.com",),
        scopes_supported=("read:orders",),
        register_route=False,
    )
    unmatched_config: SecurityConfig[_User] = SecurityConfig(
        protected_resource=delegated_resource,
        exclude=[r"^/\.well-known"],
    )
    unmatched_plugin: SecurityPlugin[_User] = SecurityPlugin(config=unmatched_config)
    unmatched_app = Litestar(route_handlers=[], plugins=[unmatched_plugin])
    with (
        pytest.warns(LitestarWarning, match="match no registered route"),
        TestClient(app=unmatched_app),
    ):
        pass


def test_litestar_security_060_websocket_and_cli_contract() -> None:
    """Verify WebSocket security helpers, close codes, and CLI command exports."""
    assert WebSocketSecurityConfig is not None
    close_codes = WebSocketCloseCodes()
    assert close_codes.unauthenticated == 4401
    assert close_codes.unauthorized == 4403
    assert close_codes.verification_unavailable == 1013
    assert callable(issue_websocket_connect_token)
    assert WebSocketConnectTokenIssuer is not None
    assert WebSocketConnectTokenService is not None

    assert security_group is not None
    assert routes_command is not None
    assert "routes" in security_group.commands


def test_litestar_security_060_public_controller_csrf_vs_exclude() -> None:
    """Verify PublicController CSRF exclusion vs SecureController exclude() + opt={'exclude_from_csrf': False}."""
    assert CSRF_REQUIRED_OPT_KEY == "csrf_required"
    csrf_config = CSRFConfig(secret="a" * 32)

    class _InvalidPublicCSRFController(PublicController):
        path = "/invalid-public"

        @post("/submit", opt={"exclude_from_csrf": False})
        async def submit(self) -> dict[str, bool]:
            return {"ok": True}

    with pytest.raises(ImproperlyConfiguredException, match="Native CSRF exclusions must be exactly True"):
        Litestar(
            route_handlers=[_InvalidPublicCSRFController],
            csrf_config=csrf_config,
            plugins=[SecurityPlugin(SecurityConfig[_User]())],
        )

    class _ExcludedPublicFormController(SecureController):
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
        route_handlers=[_ExcludedPublicFormController, _PublicLoginController],
        csrf_config=csrf_config,
        plugins=[SecurityPlugin(SecurityConfig[_User]())],
    )
    handlers_by_path = {
        (route.path, method): handler
        for route in app.routes
        for method, (handler, _) in getattr(route, "route_handler_map", {}).items()
    }
    assert handlers_by_path[("/forms/submit", "POST")].opt.get("exclude_from_csrf") is False
    assert "exclude_from_csrf" not in handlers_by_path[("/access/login", "POST")].opt
    assert handlers_by_path[("/access/status", "GET")].opt.get("exclude_from_csrf") is True


class _CustomHeaderSlot:
    name = "custom-header"

    def extract(self, connection: ASGIConnection[Any, Any, Any, Any]) -> CredentialExtraction[str]:
        del connection
        return NoCredentials()


class _CustomHeaderVerifier:
    name = "custom-header"
    slot = "custom-header"
    participates_by_default = False

    async def authenticate(
        self,
        credential: str,
        connection: ASGIConnection[Any, Any, Any, Any],
    ) -> AuthenticationOutcome[str]:
        del credential, connection
        return InvalidCredentials()


class _CustomIdentityResolver:
    async def resolve(self, claims: str) -> Principal[_User] | InvalidCredentials | VerificationUnavailable:
        return Principal(id=claims, user=_User(id=claims))


def test_litestar_security_060_custom_mechanism_openapi_and_non_default_controllers() -> None:
    """Verify custom AuthenticationMechanism OpenAPI scheme enforcement and OpenAPI route auto-detection."""
    slot = _CustomHeaderSlot()
    verifier = _CustomHeaderVerifier()
    resolver = _CustomIdentityResolver()

    with pytest.raises(
        ImproperlyConfiguredException,
        match="Authentication mechanism OpenAPI scheme name and definition must be configured together",
    ):
        AuthenticationMechanism(authenticator=verifier, resolver=resolver, scheme_name="CustomHeader")

    missing_scheme_mechanism = AuthenticationMechanism(authenticator=verifier, resolver=resolver)

    @get("/ping", auth=public())
    async def ping() -> dict[str, str]:
        return {"ok": "true"}

    with pytest.raises(
        ImproperlyConfiguredException,
        match="Authentication mechanism custom-header has no native OpenAPI security scheme",
    ):
        Litestar(
            route_handlers=[ping],
            plugins=[
                SecurityPlugin(
                    SecurityConfig[_User](
                        slots=(slot,),
                        mechanisms=(missing_scheme_mechanism,),
                    ),
                ),
            ],
        )

    valid_mechanism = AuthenticationMechanism(
        authenticator=verifier,
        resolver=resolver,
        scheme_name="CustomHeader",
        security_scheme=SecurityScheme(
            type="apiKey",
            name="X-Custom-Token",
            security_scheme_in="header",
        ),
    )

    class _UnmarkedPlainController(Controller):
        path = "/plain"

        @get("/")
        async def index(self) -> dict[str, str]:
            return {"ok": "true"}

    with pytest.raises(
        ImproperlyConfiguredException,
        match="Implicit required authentication needs at least one default-participating mechanism",
    ):
        Litestar(
            route_handlers=[_UnmarkedPlainController],
            plugins=[
                SecurityPlugin(
                    SecurityConfig[_User](
                        slots=(slot,),
                        mechanisms=(valid_mechanism,),
                    ),
                ),
            ],
        )

    class _PublicPlainController(Controller):
        path = "/plain"
        opt = {AUTH_POLICY_OPT_KEY: public()}

        @get("/")
        async def index(self) -> dict[str, str]:
            return {"ok": "true"}

    app = Litestar(
        route_handlers=[_PublicPlainController],
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    slots=(slot,),
                    mechanisms=(valid_mechanism,),
                ),
            ),
        ],
    )
    schema = app.openapi_schema
    assert schema.components.security_schemes is not None
    assert "CustomHeader" in schema.components.security_schemes

    docs_excluded_app = Litestar(
        route_handlers=[_PublicPlainController],
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    slots=(slot,),
                    mechanisms=(valid_mechanism,),
                    exclude=[r"^/docs"],
                ),
            ),
        ],
    )
    with (
        pytest.warns(LitestarWarning, match="match no registered route"),
        TestClient(app=docs_excluded_app) as client,
    ):
        response = client.get("/schema/openapi.json")
        assert response.status_code == 200

    nonprod_claims = GoogleIAPClaims(
        subject="accounts.google.com:principal://agents-nonprod.global.proj-123.agent.id.goog/ns/default/sa/bot",
    )
    assert nonprod_claims.spiffe_id == "principal://agents-nonprod.global.proj-123.agent.id.goog/ns/default/sa/bot"
    assert nonprod_claims.is_agent_identity is True
    assert nonprod_claims.is_machine_principal is True


def test_litestar_security_095_contract_upgrades() -> None:
    """Verify 0.8-0.9.5 Multi-IAP, FrozenDict, APIKey bearer, OAuth redirects, passkeys, and MFA upgrades."""
    backend = InMemorySecurityBackend()
    jwks_provider = CachedJWKSProvider(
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

    class _DummyIAPResolver:
        async def resolve(self, claims: GoogleIAPClaims) -> IdentityResolution[_User]:
            if claims.subject is not None:
                return Principal(id=claims.subject, user=_User(id=claims.subject))
            if claims.workforce_identity is not None:
                subject = claims.workforce_identity.iam_principal
                return Principal(id=subject, user=_User(id=subject))
            return NoCredentials()

    iap_a = GoogleIAPConfig(
        name="google-iap-human",
        issuer="https://cloud.google.com/iap",
        audience=GoogleIAPRequestAudience(origins=frozenset({"https://app.example.com"})),
        identity_resolver=_DummyIAPResolver(),
        jwks=jwks_provider,
        subject_required=True,
    )
    iap_b = GoogleIAPConfig(
        name="google-iap-workforce",
        header_name="X-Goog-IAP-Workforce-JWT-Assertion",
        issuer="https://cloud.google.com/iap",
        audience="/projects/123/global/backendServices/456",
        identity_resolver=_DummyIAPResolver(),
        jwks=jwks_provider,
        subject_required=False,
        additional_claim_names=frozenset({"workforce_pool_name"}),
    )
    multi_iap_config: SecurityConfig[_User] = SecurityConfig(
        iap=[iap_a, iap_b],
        jwks_warmup_failure="lazy",
    )
    assert multi_iap_config.iap_configs == (iap_a, iap_b)

    federated_claims = GoogleIAPClaims(
        subject=None,
        iam_principal="principal://agents.global.proj-123.agent.id.goog/ns/default/sa/worker",
        workforce_identity=GoogleIAPWorkforceIdentity(
            iam_principal="principal://iam.googleapis.com/locations/global/workforcePools/pool/subject/alice",
            workforce_pool_name="pool",
        ),
        additional_claims=FrozenDict({"department": "eng"}),
    )
    assert federated_claims.subject is None
    assert federated_claims.spiffe_id == "principal://agents.global.proj-123.agent.id.goog/ns/default/sa/worker"
    assert isinstance(federated_claims.additional_claims, FrozenDict)
    assert json.loads(json.dumps(federated_claims.additional_claims)) == {"department": "eng"}
    assert json.loads(msgspec.json.encode(federated_claims.additional_claims)) == {"department": "eng"}

    class _DummyAPIKeyResolver:
        async def resolve(self, claims: Any) -> IdentityResolution[_User]:
            return Principal(id=claims.subject_id, user=_User(id=claims.subject_id))

    api_key_config = APIKeyConfig(
        store=backend.api_keys,
        pepper=b"k" * 32,
        prefix="app",
        accept_authorization_bearer=True,
        identity_resolver=_DummyAPIKeyResolver(),
    )
    assert api_key_config.accept_authorization_bearer is True
    assert api_key_config.prefix == "app"

    api_key_app = Litestar(
        route_handlers=[PublicController],
        plugins=[SecurityPlugin(SecurityConfig[_User](api_key=api_key_config))],
    )
    api_key_schemes = api_key_app.openapi_schema.components.security_schemes
    assert api_key_schemes is not None
    assert {"APIKey", "APIKeyBearer"} <= set(api_key_schemes)

    oauth_params = inspect.signature(OAuthConfig).parameters
    assert oauth_params["callback_redirect"].default is True
    assert "failure_redirect" in oauth_params
    assert callable(StepUpOAuthAuthorizer.from_step_up_service)

    passkey_fields = {f.name: f for f in dataclasses.fields(PasskeyConfig)}
    assert passkey_fields["discoverable_authentication"].default is True
    assert VerifiedPasskeyAuthentication is not None

    mfa_required = MFARequired(
        challenge="chal-1",
        account_id="user-1",
        expires_at=datetime.now(UTC),
        methods=frozenset({"totp"}),
        totp_method_ids=("totp-1",),
    )
    assert mfa_required.totp_method_ids == ("totp-1",)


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


class _BareSessionProbe(ASGIMiddleware):
    async def handle(self, scope: Scope, receive: Receive, send: Send, next_app: ASGIApp) -> None:
        await next_app(scope, receive, send)


def test_litestar_security_0102_csrf_header_exemption_and_query_safe_method() -> None:
    """Verify 0.10.0-0.10.2 public CSRF issuance, header exemptions, QUERY safe method, and bare ASGI middleware."""
    assert frozenset({"GET", "HEAD", "OPTIONS", "QUERY"}) == SAFE_HTTP_METHODS
    assert CSRF_INTERNAL_EXCLUDE_KEY == "litestar_security_internal_csrf_exclude"
    assert OAUTH_BINDING_COOKIE_NAME == "__Host-litestar-security-oauth"

    with pytest.raises(ImproperlyConfiguredException, match="Public CSRF cookie issuance must be a boolean"):
        public(issue_csrf_cookie=cast("Any", "yes"))

    csrf_config = CSRFConfig(secret="a" * 32, safe_methods=cast("Any", {"GET", "HEAD", "OPTIONS", "QUERY"}))

    @get("/csrf", auth=public(issue_csrf_cookie=True))
    async def bootstrap_csrf() -> dict[str, bool]:
        return {"ok": True}

    @post("/bad-csrf", auth=public(issue_csrf_cookie=True))
    async def bad_csrf() -> dict[str, bool]:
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

    verifier = _StaticHeaderVerifier()
    resolver = _CustomIdentityResolver()
    with pytest.raises(ImproperlyConfiguredException, match="Session-capable mechanisms"):
        AuthenticationMechanism(
            authenticator=verifier,
            resolver=resolver,
            session_capable=True,
            header_credential=True,
        )
    with pytest.raises(ImproperlyConfiguredException, match="Cookie-scheme mechanisms"):
        AuthenticationMechanism(
            authenticator=verifier,
            resolver=resolver,
            scheme_name="CookieAuth",
            security_scheme=SecurityScheme(type="apiKey", name="session", security_scheme_in="cookie"),
            header_credential=True,
        )

    header_mechanism = AuthenticationMechanism(
        authenticator=verifier,
        resolver=resolver,
        scheme_name="CustomHeader",
        security_scheme=SecurityScheme(type="apiKey", name="X-Custom-Token", security_scheme_in="header"),
        header_credential=True,
    )

    @post("/mutate", auth=required("static-header"))
    async def mutate() -> dict[str, bool]:
        return {"ok": True}

    app = Litestar(
        route_handlers=[bootstrap_csrf, mutate],
        csrf_config=csrf_config,
        plugins=[
            SecurityPlugin(
                SecurityConfig[_User](
                    slots=(_StaticHeaderSlot(),),
                    mechanisms=(header_mechanism,),
                    csrf_exempt_header_credentials=True,
                ),
            ),
        ],
    )
    with TestClient(app=app) as client:
        csrf_response = client.get("/csrf")
        assert csrf_response.status_code == 200
        assert csrf_config.cookie_name in csrf_response.cookies
        header_response = client.post("/mutate", headers={"x-custom-token": "valid"})
        assert header_response.status_code == 201

    owned = OwnedSessionBackend(middleware=_BareSessionProbe(), backend=object())
    assert isinstance(owned.middleware, ASGIMiddleware)


def test_litestar_security_0102_accounts_revocation_and_operations() -> None:
    """Verify AccessTokenRevocationStore wiring and public rate-limit operation exports."""
    assert callable(AccessTokenRevocationStore.is_access_token_revoked)
    assert "access_token_revocation" in inspect.signature(LocalAuth.tokens).parameters
    assert "access_token_revocation" in inspect.signature(LocalAuth.hybrid).parameters
    assert "access_token_revocation" in {field.name for field in dataclasses.fields(LocalAuthConfig)}
    assert "revocation" in {field.name for field in dataclasses.fields(LocalBearerIdentityResolver)}
    assert operations.LOGIN in operations.RATE_LIMITED_OPERATIONS
    assert operations.LOGIN_MFA in operations.RATE_LIMITED_OPERATIONS
    assert operations.REFRESH_ROTATE in operations.RATE_LIMITED_OPERATIONS


@pytest.mark.parametrize(
    "origin",
    [
        "about://localhost",
        "blob://localhost",
        "data://localhost",
        "file://localhost",
        "https://localhost",
        "javascript://localhost",
        "vbscript://localhost",
        "tauri://localhost:1234",
    ],
)
def test_litestar_security_0102_websocket_rejects_disallowed_native_origins(origin: str) -> None:
    """Verify disallowed native WebSocket schemes and ports fail configuration validation."""
    with pytest.raises(ImproperlyConfiguredException, match="native"):
        WebSocketSecurityConfig(allowed_native_origins=frozenset({origin}))


@pytest.mark.parametrize("origin", ["http://trusted.example:0", "https://trusted.example:0"])
def test_litestar_security_0102_websocket_rejects_port_zero_http_origins(origin: str) -> None:
    """Verify HTTP(S) port 0 is rejected in WebSocketSecurityConfig.allowed_origins."""
    with pytest.raises(ImproperlyConfiguredException, match=r"HTTP\(S\)"):
        WebSocketSecurityConfig(allowed_origins=frozenset({origin}))


def test_litestar_security_0102_websocket_native_origins_and_credential_expiry() -> None:
    """Verify allowed_native_origins and credential_expires_at separation on connect tokens."""
    ws_config = WebSocketSecurityConfig(
        allowed_origins=frozenset({"https://app.example.com"}),
        allowed_native_origins=frozenset({"tauri://localhost"}),
    )
    assert ws_config.allowed_native_origins == frozenset({"tauri://localhost"})
    assert "allowed_native_origins" in inspect.signature(WebSocketConnectTokenIssuer).parameters
    assert callable(assert_websocket_connect_token_store_conformance)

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
    assert unbounded.expires_at == expires_at

    legacy = WebSocketConnectAuthorization(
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
    assert legacy.credential_expires_at == expires_at


@pytest.mark.parametrize(
    "origin",
    [
        "https://[2001:0db8::1]",
        "https://[not:an:ipv6]",
        "https://api.example.com:0",
        "https://api.example.com:0443",
        "https://API.example.com",
        "https://api.example.com:",
    ],
)
def test_litestar_security_0102_iap_rejects_non_canonical_origins(origin: str) -> None:
    """Verify GoogleIAPRequestAudience rejects non-canonical HTTPS and IPv6 origins."""
    with pytest.raises(ImproperlyConfiguredException):
        GoogleIAPRequestAudience(origins=frozenset({origin}))


@pytest.mark.parametrize("initial", [{}, {"department": "eng"}])
def test_litestar_security_0102_frozendict_blocks_reinit_and_attr_mutation(initial: dict[str, str]) -> None:
    """Verify FrozenDict raises TypeError on __init__ re-entry, __setattr__, and __delattr__."""
    frozen = FrozenDict(initial)
    frozen_any: Any = frozen
    with pytest.raises(TypeError, match="immutable"):
        frozen_any.__init__({"other": "value"})
    with pytest.raises(TypeError, match="immutable"):
        frozen_any.extra = 1
    with pytest.raises(TypeError, match="immutable"):
        del frozen_any._initialized


def test_litestar_security_0102_config_iap_accepts_custom_sequence() -> None:
    """Verify SecurityConfig.iap accepts any non-text Sequence of GoogleIAPConfig."""

    class _DummyIAPResolver:
        async def resolve(self, claims: GoogleIAPClaims) -> IdentityResolution[_User]:
            del claims
            return NoCredentials()

    jwks_provider = CachedJWKSProvider(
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
    iap_config = GoogleIAPConfig(
        name="google-iap-seq",
        issuer="https://cloud.google.com/iap",
        audience=GoogleIAPRequestAudience(origins=frozenset({"https://[2001:db8::1]"})),
        identity_resolver=_DummyIAPResolver(),
        jwks=jwks_provider,
    )
    security_config: SecurityConfig[_User] = SecurityConfig(iap=_CustomSequence((iap_config,)))
    assert security_config.iap_configs == (iap_config,)


def test_litestar_security_0110_to_0121_jwks_httpx2_oauth_apple_jwt_and_step_up() -> None:
    """Verify 0.11.0-0.12.1 JWKS loopback HTTP, httpx2, Apple Sign-In, form_post, JWT typ, and step-up binding."""
    fetcher = HttpxJWKSFetcher(allow_loopback_http=True)
    assert fetcher is not None
    with pytest.raises((TypeError, ValueError, ImproperlyConfiguredException)):
        HttpxJWKSFetcher(allow_loopback_http=cast("Any", "yes"))

    assert issubclass(FakeOAuthHTTPTransport, httpx2.AsyncBaseTransport)
    transport = FakeOAuthHTTPTransport(responses=[httpx2.Response(200, json={"ok": True})])
    assert transport is not None
    assert FakeOAuthProvider is not None

    utc_dt = aware_utc(datetime(2026, 12, 14, 12, 0, tzinfo=UTC))
    assert utc_dt.tzinfo == UTC
    with pytest.raises(ValueError):
        aware_utc(datetime(2026, 12, 14, 12, 0))

    aad = oauth_transaction_associated_data(b"a" * 32, b"b" * 32, "apple", purpose="pkce")
    assert isinstance(aad, bytes)
    assert b"pkce" in aad

    assert APPLE_ISSUER == "https://appleid.apple.com"
    assert APPLE_JWKS_URI == "https://appleid.apple.com/auth/keys"
    assert (
        APPLE_AUTHORIZATION_ENDPOINT,
        APPLE_TOKEN_ENDPOINT,
        APPLE_REVOCATION_ENDPOINT,
    ) == (
        "https://appleid.apple.com/auth/authorize",
        "https://appleid.apple.com/auth/token",
        "https://appleid.apple.com/auth/revoke",
    )
    assert frozenset({"name", "email"}) == APPLE_DEFAULT_SCOPES
    assert APPLE_PRIVATE_RELAY_DOMAIN == "privaterelay.appleid.com"

    source = apple_jwks_source()
    assert source.issuer == APPLE_ISSUER
    assert source.jwks_uri == APPLE_JWKS_URI
    assert is_private_relay_email("anon@privaterelay.appleid.com") is True
    assert is_private_relay_email("user@example.com") is False

    profile = parse_apple_user('{"name": {"firstName": "Ada", "lastName": "Lovelace"}, "email": "ada@example.com"}')
    assert isinstance(profile, AppleUserProfile)
    assert isinstance(profile.name, AppleUserName)
    assert profile.email == "ada@example.com"
    assert AppleNativeUser(first_name="Ada", last_name="Lovelace").to_profile().display_name == "Ada Lovelace"
    sample_id_token = "-".join(("tok", "redacted"))
    native_req = AppleNativeExchange(identity_token=sample_id_token)
    assert sample_id_token not in repr(native_req)
    assert AppleNativeExchangeOutcome is not None
    assert AppleServerNotification is not None
    assert AppleServerNotificationVerifier is not None
    assert AppleServerNotificationPayload(payload="jwt-payload").payload == "jwt-payload"
    assert {e.value for e in AppleServerNotificationEventType} == {
        "email-disabled",
        "email-enabled",
        "consent-revoked",
        "account-delete",
    }
    assert callable(AppleClientSecretSigner.mint)
    assert callable(AppleClientSecretSigner.for_client)

    jwks_provider = CachedJWKSProvider(entries=[source], fetcher=fetcher)
    native_only_apple = AppleOAuthProvider(client_id="com.example.ios", jwks=jwks_provider)
    assert callable(native_only_apple.verify_identity_token)
    assert callable(native_only_apple.exchange_native)
    with pytest.raises((ValueError, ImproperlyConfiguredException)):
        OAuthProviderRegistration.apple(
            provider=native_only_apple,
            redirect_uri="https://app.example.com/auth/oauth/apple/callback",
        )

    assert "exchange_authorization_code" in dir(OAuthProviderClient)
    assert "response_modes" in dir(OAuthLifecycleService)
    assert "response_mode" in inspect.signature(OAuthConfig).parameters
    form_cb = OAuthFormPostCallback(state="state-secret", code="code-secret")
    assert "state-secret" not in repr(form_cb)
    assert "code-secret" not in repr(form_cb)
    cookie = oauth_binding_cookie("binding-token", samesite="none")
    assert cookie.samesite == "none"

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

    untyped_cfg = JWTValidationConfig(
        issuer="https://auth.example.com",
        audiences=frozenset({"https://api.example.com"}),
        algorithms=frozenset({"RS256"}),
        access_token_profile=True,
        allow_missing_token_type=True,
    )
    assert untyped_cfg.allow_missing_token_type is True
    with pytest.raises(ImproperlyConfiguredException):
        JWTValidationConfig(
            issuer="https://auth.example.com",
            audiences=frozenset({"https://api.example.com"}),
            algorithms=frozenset({"RS256"}),
            access_token_profile=False,
            allow_missing_token_type=True,
        )

    selector = BearerSlotSelector(issuers=frozenset({"https://auth.example.com"}), allow_missing_token_type=True)
    assert selector.allow_missing_token_type is True
    assert BearerTokenSlot is not None
    assert CompositeBearerConfig is not None
    assert callable(request_transport_binding)
    assert callable(StepUpOAuthAuthorizer.from_step_up_service)
