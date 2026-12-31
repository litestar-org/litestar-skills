"""Upstream contract verification for litestar-autowire."""

import inspect
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import litestar_autowire
import pytest
from dishka import Provider, Scope, make_async_container
from dishka.integrations.litestar import DishkaRouter, setup_dishka
from litestar import Litestar, Router
from litestar.config.app import AppConfig
from litestar.events import EventListener
from litestar.plugins.base import InitPlugin
from litestar.testing import TestClient
from litestar_autowire import (
    AutowireConfig,
    AutowireContext,
    AutowireLoader,
    AutowirePlugin,
    DishkaIntegration,
    QueuesIntegration,
    clear_autowire_cache,
    discover_controllers,
    discover_feature_packages,
    discover_listeners,
    discover_queue_tasks,
    find_controllers_in_module,
    find_listeners_in_module,
)
from litestar_autowire.integrations import detect_integrations, resolve_dotted_callable
from litestar_security import Principal, SecurityConfig, SecurityPlugin
from litestar_security.providers import APIKeyConfig
from litestar_security.testing import InMemorySecurityBackend

NON_CALLABLE_ATTR = "not-a-callable"
RECORDED_DOTTED_LOADS: list[str] = []


class _ContractGreetingService:
    """Runtime service used to verify Dishka controller wiring."""

    def greet(self) -> str:
        """Return a static greeting payload."""
        return "hello"


class _ContractAuditIntegration:
    """Custom integration verifying the AutowireIntegration protocol."""

    name = "audit"

    def on_autowire(self, context: AutowireContext) -> None:
        """Record discovered feature packages on AppConfig state."""
        context.app_config.state["autowire_domains"] = context.feature_packages


class _DummyAPIKeyResolver:
    """Minimal API key identity resolver for plugin ordering tests."""

    async def resolve(self, claims: Any) -> Principal[str]:
        """Return a principal matching the claim subject."""
        return Principal(id=claims.subject_id, user=claims.subject_id)


def dotted_loader_target(module_path: str) -> int:
    """Callable resolved via dotted string by AutowireLoader tests."""
    RECORDED_DOTTED_LOADS.append(module_path)
    return 3


def _make_contract_greeting_provider() -> Provider:
    """Build a request-scoped Dishka provider for _ContractGreetingService."""
    provider = Provider(scope=Scope.REQUEST)
    provider.provide(_ContractGreetingService)
    return provider


def _write_accounts_domain(root: Path, package_root: str = "autowire_contract_app") -> None:
    """Create a PEP 420 accounts domain with controller, listener, and handler modules."""
    domain_dir = root / package_root / "domains" / "accounts"
    domain_dir.mkdir(parents=True)
    (domain_dir / "controllers.py").write_text(
        """
from litestar import Controller, get


class AccountController(Controller):
    path = "/accounts"

    @get()
    async def list_accounts(self) -> dict[str, str]:
        return {"domain": "accounts"}
""",
        encoding="utf-8",
    )
    (domain_dir / "events.py").write_text(
        """
from litestar.events import listener


@listener("account.created")
async def on_account_created() -> None:
    return None
""",
        encoding="utf-8",
    )
    (domain_dir / "handlers.py").write_text("HANDLER_COUNT = 2\n", encoding="utf-8")


def _write_broken_dep_domain(root: Path) -> None:
    """Create a domain controller module whose import dependency is missing."""
    broken_dir = root / "autowire_broken_dep_app" / "domains" / "billing"
    broken_dir.mkdir(parents=True)
    (broken_dir / "controllers.py").write_text(
        "import definitely_missing_internal_dependency_xyz\n",
        encoding="utf-8",
    )


def _write_dishka_domains(root: Path) -> None:
    """Create valid and TYPE_CHECKING-only Dishka domain packages."""
    domain_dir = root / "autowire_dishka_app" / "domains" / "greetings"
    domain_dir.mkdir(parents=True)
    (domain_dir / "controllers.py").write_text(
        f"""
from __future__ import annotations

from dishka import FromDishka
from litestar import Controller, get
from {__name__} import _ContractGreetingService


class GreetingController(Controller):
    path = "/greetings"

    @get()
    async def greet(self, service: FromDishka[_ContractGreetingService]) -> dict[str, str]:
        return {{"greeting": service.greet()}}


class PlainController(Controller):
    path = "/plain"

    @get()
    async def index(self) -> dict[str, str]:
        return {{"plain": "ok"}}
""",
        encoding="utf-8",
    )
    broken_dir = root / "autowire_broken_dishka_app" / "domains" / "broken"
    broken_dir.mkdir(parents=True)
    (broken_dir / "controllers.py").write_text(
        """
from __future__ import annotations

from typing import TYPE_CHECKING
from dishka import FromDishka
from litestar import Controller, get

if TYPE_CHECKING:
    class TypeCheckingOnlyService:
        pass


class BrokenController(Controller):
    path = "/broken"

    @get()
    async def broken(self, service: FromDishka[TypeCheckingOnlyService]) -> dict[str, str]:
        return {"broken": "never"}
""",
        encoding="utf-8",
    )


def test_exports_and_public_surface() -> None:
    """Verify exact public exports, InitPlugin inheritance, and submodule helpers."""
    assert litestar_autowire.__project__ == "litestar-autowire"
    assert issubclass(AutowirePlugin, InitPlugin)
    assert set(litestar_autowire.__all__) == {
        "AutowireConfig",
        "AutowireContext",
        "AutowireIntegration",
        "AutowireLoader",
        "AutowirePlugin",
        "DishkaIntegration",
        "FeatureFilter",
        "QueuesIntegration",
        "__project__",
        "__version__",
        "clear_autowire_cache",
        "discover_controllers",
        "discover_feature_packages",
        "discover_listeners",
        "discover_queue_tasks",
        "find_controllers_in_module",
        "find_listeners_in_module",
    }
    assert not hasattr(litestar_autowire, "detect_integrations")
    assert callable(detect_integrations)
    assert callable(resolve_dotted_callable)


@pytest.mark.parametrize(
    "absent_symbol",
    [
        "AutowireRegistry",
        "DomainMetadata",
        "DiscoveredCLI",
        "DiscoveredController",
        "DiscoveredJob",
        "DiscoveredProvider",
        "DiscoveredSchema",
        "DiscoveredSignal",
        "LitestarQueuesIntegration",
        "SAQIntegration",
    ],
)
def test_absent_top_level_symbols(absent_symbol: str) -> None:
    """Verify unshipped and retired symbols are absent from litestar_autowire."""
    assert not hasattr(litestar_autowire, absent_symbol)


def test_config_and_loader_signatures_and_defaults() -> None:
    """Verify keyword-only signatures and default configuration values."""
    config_params = list(inspect.signature(AutowireConfig.__init__).parameters.values())[1:]
    assert all(param.kind is inspect.Parameter.KEYWORD_ONLY for param in config_params)

    loader_params = list(inspect.signature(AutowireLoader.__init__).parameters.values())[1:]
    assert [param.name for param in loader_params] == ["name", "modules", "loader"]
    assert all(param.kind is inspect.Parameter.KEYWORD_ONLY for param in loader_params)

    config = AutowireConfig(
        domain_packages="app.domain",
        integrations=["dishka", "queues", _ContractAuditIntegration()],
    )
    assert config.domain_packages == ("app.domain",)
    assert config.include_features is None
    assert config.exclude_features == ()
    assert config.feature_filter is None
    assert config.detect_integrations is True
    assert config.discover_controllers is True
    assert config.discover_listeners is True
    assert config.controller_modules == ("controllers", "routes", "controller", "route")
    assert config.listener_modules == ("events", "listeners")
    assert config.task_modules == ("jobs",)
    assert config.router_class is None
    assert config.before_request is None
    assert config.after_response is None
    assert config.force_reload_tasks is False
    assert config.log_discovered is True
    assert config.integration_enabled("dishka") is True
    assert config.integration_enabled("queues") is True
    assert config.integration_enabled("audit") is True
    assert config.integration_enabled("custom") is False
    assert isinstance(config.integrations[0], DishkaIntegration)
    assert isinstance(config.integrations[1], QueuesIntegration)
    assert isinstance(config.integrations[2], _ContractAuditIntegration)


def test_config_context_and_loader_validation_errors() -> None:
    """Verify fail-closed validation rules for config, context, and loaders."""
    config = AutowireConfig(domain_packages="app.domain")
    context = AutowireContext(
        app_config=AppConfig(),
        config=config,
        feature_packages=("app.domain",),
        controllers=[],
        listeners=[],
    )
    context.task_names.update({"task.a", "task.b"})
    context.record_task_count(3)
    assert context.task_count == 5

    with pytest.raises(ValueError, match="zero or greater"):
        context.record_task_count(-1)
    with pytest.raises(TypeError, match="Task count must be an integer"):
        context.record_task_count(cast("Any", True))
    with pytest.raises(TypeError, match="renamed to integrations"):
        AutowireConfig(extensions=["dishka"])
    with pytest.raises(TypeError, match="feature_filter must be a callable"):
        AutowireConfig(feature_filter=cast("Any", "not-callable"))
    with pytest.raises(ValueError, match="Unsupported Autowire integration"):
        AutowireConfig(integrations=["unknown"])
    with pytest.raises(ValueError, match="Duplicate Autowire integration name"):
        AutowireConfig(integrations=["dishka", "dishka"])
    with pytest.raises(TypeError, match="non-empty string 'name'"):
        AutowireConfig(integrations=[cast("Any", object())])
    with pytest.raises(ValueError, match="non-empty name"):
        AutowireLoader(name="", modules="jobs", loader=lambda _mod: None)
    with pytest.raises(ValueError, match="non-empty name"):
        AutowireLoader(name="   ", modules="jobs", loader=lambda _mod: None)
    with pytest.raises(ValueError, match="non-empty dotted callable string"):
        AutowireLoader(name="blank", modules="jobs", loader="   ")
    with pytest.raises(ValueError, match="conflict with built-in integration"):
        AutowireConfig(integrations=[AutowireLoader(name="dishka", modules="jobs", loader=lambda _mod: None)])
    with pytest.raises(ValueError, match=r"Dotted callables must use 'pkg\.module:func'"):
        resolve_dotted_callable(".relative.mod:fn")


@pytest.mark.parametrize(
    ("bad_spec", "exc_type", "match"),
    [
        ("invalid_without_sep", ValueError, r"Dotted callables must use 'pkg\.module:func'"),
        ("nonexistent_autowire_pkg_xyz:func", ValueError, "Could not import module for dotted callable"),
        (f"{__name__}:missing_callable_xyz", ValueError, "does not define 'missing_callable_xyz'"),
        (f"{__name__}:NON_CALLABLE_ATTR", TypeError, "is not callable"),
    ],
)
def test_loader_rejects_invalid_dotted_specs(
    bad_spec: str,
    exc_type: type[Exception],
    match: str,
) -> None:
    """Verify AutowireLoader rejects malformed, missing, and non-callable dotted specs."""
    context = AutowireContext(
        app_config=AppConfig(),
        config=AutowireConfig(domain_packages="app.domain"),
        feature_packages=("app.domain",),
        controllers=[],
        listeners=[],
    )
    with pytest.raises(exc_type, match=match):
        AutowireLoader(name="bad", modules="handlers", loader=bad_spec).on_autowire(context)


def test_discovery_and_loader_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify PEP 420 discovery, AutowireLoader callables/strings, bool returns, and fail-fast imports."""
    clear_autowire_cache()
    RECORDED_DOTTED_LOADS.clear()
    _write_accounts_domain(tmp_path)
    _write_broken_dep_domain(tmp_path)
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    loaded_modules: list[str] = []

    def record_module(module_path: str) -> int:
        loaded_modules.append(module_path)
        return 2

    try:
        features = discover_feature_packages(["autowire_contract_app.domains"])
        assert features == ("autowire_contract_app.domains", "autowire_contract_app.domains.accounts")
        controllers = discover_controllers(["autowire_contract_app.domains"])
        listeners = discover_listeners(["autowire_contract_app.domains"])
        assert [cls.__name__ for cls in controllers] == ["AccountController"]
        assert len(listeners) == 1
        assert find_controllers_in_module(sys.modules["autowire_contract_app.domains.accounts.controllers"]) == (
            controllers
        )
        assert find_listeners_in_module(sys.modules["autowire_contract_app.domains.accounts.events"]) == listeners
        assert find_listeners_in_module(cast("Any", SimpleNamespace(bare=EventListener("bare.event")))) == []

        plugin = AutowirePlugin(
            AutowireConfig(
                domain_packages=["autowire_contract_app.domains"],
                router_class=Router,
                integrations=[
                    _ContractAuditIntegration(),
                    AutowireLoader(name="handlers_callable", modules="handlers", loader=record_module),
                    AutowireLoader(
                        name="handlers_dotted",
                        modules=["handlers"],
                        loader=f"{__name__}:dotted_loader_target",
                    ),
                    AutowireLoader(
                        name="handlers_dotted_attr",
                        modules=["handlers"],
                        loader=f"{__name__}.dotted_loader_target",
                    ),
                ],
            )
        )
        app = Litestar(plugins=[plugin])
        with TestClient(app=app) as client:
            response = client.get("/accounts")
        assert response.status_code == 200
        assert response.json() == {"domain": "accounts"}
        assert app.state["autowire_domains"] == features
        assert loaded_modules == ["autowire_contract_app.domains.accounts.handlers"]
        assert RECORDED_DOTTED_LOADS == ["autowire_contract_app.domains.accounts.handlers"] * 2

        bool_ctx = AutowireContext(
            app_config=AppConfig(),
            config=AutowireConfig(domain_packages=["autowire_contract_app.domains"]),
            feature_packages=features,
            controllers=[],
            listeners=[],
        )
        AutowireLoader(name="bool_ignored", modules="handlers", loader=lambda _mod: True).on_autowire(bool_ctx)
        assert bool_ctx.loaded_task_count == 0
        assert bool_ctx.task_count == 0

        with pytest.raises(ModuleNotFoundError) as exc_info:
            discover_controllers(["autowire_broken_dep_app.domains"])
        assert exc_info.value.name == "definitely_missing_internal_dependency_xyz"
    finally:
        clear_autowire_cache()
        RECORDED_DOTTED_LOADS.clear()


def test_plugin_ordering_with_security(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify AutowirePlugin registered before SecurityPlugin applies auth policies and exclusions."""
    clear_autowire_cache()
    _write_accounts_domain(tmp_path, package_root="autowire_security_app")
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        api_key_cfg = APIKeyConfig(
            store=InMemorySecurityBackend().api_keys,
            pepper=b"p" * 32,
            identity_resolver=_DummyAPIKeyResolver(),
        )
        protected_cfg: SecurityConfig[str] = SecurityConfig(api_key=api_key_cfg)
        protected_app = Litestar(
            plugins=[
                AutowirePlugin(AutowireConfig(domain_packages=["autowire_security_app.domains"])),
                SecurityPlugin(config=protected_cfg),
            ],
        )
        with TestClient(app=protected_app) as client:
            assert client.get("/accounts").status_code == 401

        excluded_cfg: SecurityConfig[str] = SecurityConfig(api_key=api_key_cfg, exclude=[r"^/accounts$"])
        excluded_app = Litestar(
            plugins=[
                AutowirePlugin(AutowireConfig(domain_packages=["autowire_security_app.domains"])),
                SecurityPlugin(config=excluded_cfg),
            ],
        )
        with TestClient(app=excluded_app) as client:
            assert client.get("/accounts").status_code == 200
    finally:
        clear_autowire_cache()


def test_queue_task_discovery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify discover_queue_tasks delegates arguments and fails when discover_tasks is absent."""
    clear_autowire_cache()
    _write_accounts_domain(tmp_path, package_root="autowire_queue_app")
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    queue_calls: list[tuple[str, str, bool]] = []

    def fake_discover_tasks(package_name: str, *, subpackage: str, force_reload: bool) -> list[str]:
        queue_calls.append((package_name, subpackage, force_reload))
        return [f"{package_name}.{subpackage}.send_invoice"]

    try:
        monkeypatch.setitem(sys.modules, "litestar_queues", SimpleNamespace(discover_tasks=fake_discover_tasks))
        assert discover_queue_tasks(["autowire_queue_app.domains"], module_names=("jobs",), force_reload=True) == (
            "autowire_queue_app.domains.jobs.send_invoice",
        )
        assert queue_calls == [("autowire_queue_app.domains", "jobs", True)]

        monkeypatch.setitem(sys.modules, "litestar_queues", SimpleNamespace())
        with pytest.raises(RuntimeError, match="does not expose discover_tasks"):
            discover_queue_tasks(["autowire_queue_app.domains"])
    finally:
        clear_autowire_cache()


def test_dishka_router_mutation_and_future_annotations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify Dishka router selection, get_route_handlers mutation, and future annotations."""
    clear_autowire_cache()
    _write_dishka_domains(tmp_path)
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        preserve_ctx = AutowireContext(
            app_config=AppConfig(),
            config=AutowireConfig(router_class=Router, integrations=["dishka"]),
            feature_packages=(),
            controllers=[],
            listeners=[],
            router_class=Router,
        )
        DishkaIntegration().on_autowire(preserve_ctx)
        assert preserve_ctx.router_class is Router

        default_ctx = AutowireContext(
            app_config=AppConfig(),
            config=AutowireConfig(integrations=["dishka"]),
            feature_packages=(),
            controllers=[],
            listeners=[],
            router_class=None,
        )
        DishkaIntegration().on_autowire(default_ctx)
        assert default_ctx.router_class is DishkaRouter

        discovered = discover_controllers(["autowire_dishka_app.domains"])
        greeting_cls = next(cls for cls in discovered if cls.__name__ == "GreetingController")
        plain_cls = next(cls for cls in discovered if cls.__name__ == "PlainController")
        assert "get_route_handlers" not in greeting_cls.__dict__
        assert "get_route_handlers" not in plain_cls.__dict__

        with pytest.MonkeyPatch.context() as inner_mp:
            inner_mp.setattr(greeting_cls, "get_route_handlers", greeting_cls.get_route_handlers)
            inner_mp.setattr(plain_cls, "get_route_handlers", plain_cls.get_route_handlers)
            dishka_app = Litestar(
                plugins=[
                    AutowirePlugin(
                        AutowireConfig(domain_packages=["autowire_dishka_app.domains"], integrations=["dishka"])
                    )
                ]
            )
            setup_dishka(make_async_container(_make_contract_greeting_provider()), dishka_app)
            assert "get_route_handlers" in greeting_cls.__dict__
            assert "get_route_handlers" in plain_cls.__dict__
            with TestClient(app=dishka_app) as client:
                assert client.get("/greetings").json() == {"greeting": "hello"}
                assert client.get("/plain").json() == {"plain": "ok"}

            unconfigured_app = Litestar(route_handlers=[greeting_cls], debug=True)
            with TestClient(app=unconfigured_app, raise_server_exceptions=False) as client:
                resp = client.get("/greetings")
                assert resp.status_code == 500
                assert "dishka_container" in resp.text

        assert "get_route_handlers" not in greeting_cls.__dict__
        assert "get_route_handlers" not in plain_cls.__dict__
        with TestClient(app=Litestar(route_handlers=[Router(path="/", route_handlers=[plain_cls])])) as client:
            assert client.get("/plain").json() == {"plain": "ok"}

        with pytest.raises(NameError, match="TypeCheckingOnlyService"):
            Litestar(
                plugins=[
                    AutowirePlugin(
                        AutowireConfig(domain_packages=["autowire_broken_dishka_app.domains"], integrations=["dishka"])
                    )
                ]
            )
    finally:
        clear_autowire_cache()


def test_feature_filtering_detection_and_worker_helpers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify pre-import feature filtering, worker helpers, auto-wrapping, and detection."""
    clear_autowire_cache()
    root_dir = tmp_path / "autowire_filter_app" / "domains"
    allowed_dir = root_dir / "billing"
    skipped_dir = root_dir / "legacy"
    allowed_dir.mkdir(parents=True)
    skipped_dir.mkdir(parents=True)
    (allowed_dir / "controllers.py").write_text(
        """
from litestar import Controller, get


class BillingController(Controller):
    path = "/billing"

    @get()
    async def status(self) -> dict[str, str]:
        return {"feature": "billing"}
""",
        encoding="utf-8",
    )
    (skipped_dir / "controllers.py").write_text(
        'raise RuntimeError("excluded feature must never be imported")\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])

    try:
        cfg = AutowireConfig(
            domain_packages="autowire_filter_app.domains",
            include_features="billing",
            exclude_features=["legacy"],
        )
        assert cfg.resolve_feature_packages() == ("autowire_filter_app.domains.billing",)
        assert "autowire_filter_app.domains.legacy.controllers" not in sys.modules

        controllers = discover_controllers("autowire_filter_app.domains", include_features=["billing"])
        assert [cls.__name__ for cls in controllers] == ["BillingController"]
        assert "autowire_filter_app.domains.legacy.controllers" not in sys.modules

        seen_before: list[str] = []

        def _record_path(req: Any) -> None:
            seen_before.append(str(req.url.path))

        hook_app = Litestar(
            plugins=[
                AutowirePlugin(
                    AutowireConfig(
                        domain_packages="autowire_filter_app.domains",
                        include_features=["billing"],
                        before_request=_record_path,
                    )
                )
            ]
        )
        with TestClient(app=hook_app) as client:
            assert client.get("/billing").status_code == 200
        assert seen_before == ["/billing"]

        detect_ctx = AutowireContext(
            app_config=AppConfig(),
            config=cfg,
            feature_packages=("autowire_filter_app.domains.billing",),
            controllers=controllers,
            listeners=[],
        )
        assert detect_integrations(detect_ctx) == ()

        monkeypatch.setitem(sys.modules, "litestar_queues", SimpleNamespace())
        with pytest.raises(RuntimeError, match="does not expose discover_tasks"):
            cfg.load_queue_tasks()
    finally:
        clear_autowire_cache()
